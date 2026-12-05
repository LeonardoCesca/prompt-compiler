import argparse
import json
import os
import platform
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unicodedata import normalize

from benchmarks.evaluate import LABELS, LANGUAGES, evaluate, load_cases
from benchmarks.metrics import measured
from prompt_compiler.reporting import ENGINE_VERSION, GRAMMAR_HASH, RULES_HASH

from .generate import MEASUREMENT_SEED
from .provenance import ROOT, records, verify_public
from .suite import DEVELOPMENT_COUNTS, DEVELOPMENT_SEED, REGRESSION_COUNTS, REGRESSION_SEED, run_task, tasks

FULL = {"math": 10_000, "equivalent": 500, "bilingual": 300, "adversarial": 300, "negative": 500, "repair": 300}


def _summary(rows):
    attempts = len(rows)
    summary = {
        "checks": measured(sum(row["success"] for row in rows), attempts),
        "by_family": {family: measured(sum(row["success"] for row in rows if row["family"] == family), count)
                      for family, count in sorted(Counter(row["family"] for row in rows).items())},
        "failures": [row for row in rows if not row["success"]][:20],
    }
    if rows[0]["suite"] in {"math", "equivalent", "bilingual"}:
        summary.update({
            "oracle_agreement": measured(sum(row["oracle_agreement"] for row in rows), attempts),
            "semantic_agreement": measured(sum(row["semantic_agreement"] for row in rows), attempts),
            "witness_validity": measured(sum(row["witnesses_valid"] for row in rows), sum(row["witnesses_checked"] for row in rows)),
            "formal_coverage": measured(sum(row["formalized"] for row in rows), sum(row["instructions"] for row in rows)),
            "expected_outcomes": dict(sorted(Counter(row["expected"] for row in rows).items())),
            "observed_outcomes": dict(sorted(Counter(row["observed"] for row in rows).items())),
            "max_obligations": max(row["rule_count"] for row in rows),
            "nested_cases": sum(row["nested"] for row in rows),
            "exception_cases": sum(row["has_exception"] for row in rows),
        })
    if rows[0]["suite"] == "repair":
        delivered = [row for row in rows if row.get("delivered")]
        summary.update({
            "delivery": measured(len(delivered), attempts),
            "invalid_delivered": measured(sum(not row["success"] for row in delivered), len(delivered)),
            "preservation": measured(sum(row["preserved"] for row in delivered), len(delivered)),
            "resolution": measured(sum(row["compatible"] for row in delivered), len(delivered)),
            "new_conflicts": measured(sum(row["new_conflict"] for row in delivered), len(delivered)),
            "abstention_reasons": dict(sorted(Counter(row["reason"] for row in rows if not row["delivered"]).items())),
        })
    if rows[0]["suite"] in {"adversarial", "negative"}:
        key = "false_proof" if rows[0]["suite"] == "adversarial" else "false_positive"
        eligible = sum(row.get("expected") not in {"proven", "limit"} for row in rows)
        summary["false_findings"] = measured(sum(row.get(key, False) for row in rows), eligible)
        summary["false_proofs"] = measured(sum(row.get("false_proof", False) for row in rows), eligible)
    return summary


def _assess(prompts, suites, mode):
    rows = []

    def check(name, value, threshold, *, lower=True, ci=None, empirical=False):
        meets = value is not None and (value >= threshold if lower else value <= threshold)
        supports = meets and (empirical or (ci is not None and (
            ci[0] >= threshold if lower else ci[1] <= threshold
        )))
        status = "INSUFFICIENT_EVIDENCE" if value is None or (meets and not supports) else (
            "PASS" if meets else "FAIL"
        )
        rows.append({"gate": name, "value": value, "operator": ">=" if lower else "<=",
                     "threshold": threshold, "ci95": ci, "status": status})

    for source in ("independent", "public"):
        if source not in prompts:
            continue
        group = prompts[source]["groups"]["all"]
        score = group["prompt_level"]
        for metric, threshold, lower in (
            ("precision", .95, True), ("recall", .90, True), ("f1_score", .92, True),
            ("false_positive_rate", .05, False), ("false_negative_rate", .10, False),
        ):
            check(f"{source}.{metric}", score[metric], threshold, lower=lower, ci=score["ci95"][metric])
        coverage = group["semantic_coverage"]
        check(f"{source}.semantic_coverage", coverage["value"], .90, ci=coverage["ci95"])
    for spec, suite, key, threshold, lower in (
        ("bilingual_equivalence", "bilingual", "checks", .95, True),
        ("mathematical_oracle_agreement", "math", "oracle_agreement", 1., True),
        ("math_witness_validity", "math", "witness_validity", 1., True),
        ("equivalent_pair_witness_validity", "equivalent", "witness_validity", 1., True),
        ("bilingual_pair_witness_validity", "bilingual", "witness_validity", 1., True),
        ("repair_preservation", "repair", "preservation", 1., True),
        ("repair_resolution", "repair", "resolution", 1., True),
        ("repair_new_conflicts", "repair", "new_conflicts", 0., False),
    ):
        metric = suites[suite][key]
        check(spec, metric["value"], threshold, lower=lower, ci=metric["ci95"], empirical=threshold in {0., 1.})
    critical = sum(
        suites[name]["checks"]["denominator"] - suites[name]["checks"]["numerator"]
        for name in ("math", "equivalent", "bilingual")
    ) + suites["repair"]["invalid_delivered"]["numerator"] + sum(
        suites[name]["false_proofs"]["numerator"] for name in ("adversarial", "negative")
    )
    critical += sum(
        len({label for label in item["predicted"] if label in {
            "contradiction", "impossible_context", "coverage_gap", "unreachable_condition",
        }} - set(item["expected"])) > 0
        for source in ("independent", "public") for item in prompts.get(source, {}).get("mismatches", ())
    )
    check("observed_critical_failures", critical, 0, lower=False, empirical=True)
    if any(row["status"] == "FAIL" for row in rows):
        classification = "NOT_READY"
    elif mode != "full" or any(row["status"] == "INSUFFICIENT_EVIDENCE" for row in rows):
        classification = "INSUFFICIENT_EVIDENCE"
    else:
        classification = "READY"
    return {"classification": classification, "criteria": rows, "observed_critical_failures": critical}


def evaluation_corpora():
    """Load the frozen corpora and reject overlap with earlier stages."""
    corpora = {"historical": load_cases("holdout"), "independent": records("independent"), "public": records("public")}
    earlier = load_cases("development") + load_cases("regression") + corpora["historical"]
    seen = {" ".join(normalize("NFC", item["prompt"]).casefold().split()) for item in earlier}
    for name in ("independent", "public"):
        cases = corpora[name]
        if len(cases) != 100 or len({item["id"] for item in cases}) != 100:
            raise ValueError(f"Expected 100 distinct case IDs in {name}.")
        for case in cases:
            text = " ".join(normalize("NFC", case["prompt"]).casefold().split())
            if not text or text in seen:
                raise ValueError(f"Evaluation prompt is empty or already present: {case['id']}.")
            if case["language"] not in LANGUAGES or set(case["labels"]) - LABELS:
                raise ValueError(f"Invalid annotation: {case['id']}.")
            seen.add(text)
    return corpora


def measure(*, mode, workers):
    start = perf_counter()
    full = mode == "full"
    count = FULL if full else DEVELOPMENT_COUNTS
    seed_value = MEASUREMENT_SEED if full else DEVELOPMENT_SEED
    datasets = evaluation_corpora() if full else {name: load_cases(name) for name in ("development", "regression")}
    excluded = {task.problem for counts, seed in ((DEVELOPMENT_COUNTS, DEVELOPMENT_SEED),
                                                 (REGRESSION_COUNTS, REGRESSION_SEED))
                for task in tasks(counts, seed_value=seed) if task.problem is not None} if full else set()
    surface_offset = 1_200 if full else 0
    inputs = list(tasks(count, seed_value=seed_value, excluded=excluded, surface_offset=surface_offset))
    digest = sha256("\n".join(repr(item) for item in inputs).encode()).hexdigest()
    summary = defaultdict(list)

    def collect(results):
        for index, row in enumerate(results, 1):
            summary[row["suite"]].append(row)
            if index % 1000 == 0:
                suite = row["suite"]
                recent = summary[suite]
                print(f"{index}/{len(inputs)} cases, {suite}: {sum(r['success'] for r in recent)}/{len(recent)} passed",
                      file=sys.stderr, flush=True)

    if workers == 1:
        collect(map(run_task, inputs))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            collect(pool.map(run_task, inputs, chunksize=12))
    suites = {key: _summary(rows) for key, rows in summary.items()}
    if {name: len(results) for name, results in summary.items()} != count:
        raise RuntimeError("The reliability matrix did not execute every scheduled case.")
    prompt_results = {key: evaluate(cases) for key, cases in datasets.items()}
    runtime = ROOT.parents[1] / "prompt_compiler"
    runtime_digest = sha256()
    for path in sorted(runtime.rglob("*")):
        if path.suffix in {".py", ".lark", ".json"}:
            runtime_digest.update(path.relative_to(runtime).as_posix().encode() + b"\0")
            runtime_digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return {
        "engine_version": ENGINE_VERSION, "grammar_hash": GRAMMAR_HASH, "rules_hash": RULES_HASH,
        "configuration": {"mode": mode, "workers": workers, "hypothesis_seed": seed_value,
                          "excluded_development_and_regression_models": len(excluded), "surface_offset": surface_offset,
                          "scenario_digest": digest, "python": platform.python_version(),
                          "platform": platform.platform(), "hypothesis": version("hypothesis"),
                          "z3_solver": version("z3-solver"), "runtime_sha256": runtime_digest.hexdigest()},
        "execution_seconds": round(perf_counter() - start, 3),
        "corpus_integrity": {name: sha256((ROOT / f"{name}.jsonl").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                             for name in datasets if name in {"independent", "public"}},
        "provenance": verify_public() if full else None, "synthetic": suites, "prompts": prompt_results,
        "quality_gate": _assess(prompt_results, suites, mode),
    }


def main():
    parser = argparse.ArgumentParser(description="Run the offline Prompt Compiler reliability matrix.")
    parser.add_argument("--smoke", action="store_true", help="Use development seeds and a smaller suite.")
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-ready", action="store_true", help="Exit nonzero when the release is not ready.")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    artifact = measure(mode="smoke" if args.smoke else "full", workers=args.workers)
    body = json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(body, encoding="utf-8")
        print(artifact["quality_gate"]["classification"])
    else:
        print(body, end="")
    return int(args.require_ready and artifact["quality_gate"]["classification"] != "READY")


if __name__ == "__main__":
    raise SystemExit(main())

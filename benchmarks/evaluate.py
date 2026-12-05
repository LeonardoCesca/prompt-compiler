import argparse
import json
import math
import platform
import statistics
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter_ns

from benchmarks.metrics import confusion_intervals, measured
from prompt_compiler.engine import analyze
from prompt_compiler.models import Status
from prompt_compiler.reporting import ENGINE_VERSION, GRAMMAR_HASH, RULES_HASH

ROOT = Path(__file__).resolve().parent
LANGUAGES = ("en", "pt")
LINGUISTIC = {"ambiguity", "semantic_conflict"}
VERIFICATION = {"contradiction", "unreachable_condition", "impossible_context", "coverage_gap"}
LABELS = LINGUISTIC | VERIFICATION


def load_cases(split="development"):
    if split == "holdout":
        pairs = json.loads((ROOT / "holdout" / "pairs.json").read_text(encoding="utf-8"))
        cases = [{"id": f"{language}-{pair['id']}", "language": language, "prompt": pair[language],
                  "labels": pair["labels"]} for pair in pairs for language in LANGUAGES]
    else:
        cases = json.loads((ROOT / split / "cases.json").read_text(encoding="utf-8"))
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Benchmark case IDs must be unique.")
    if any(case["language"] not in LANGUAGES or set(case["labels"]) - LABELS for case in cases):
        raise ValueError("Invalid benchmark annotation.")
    return cases


def predicted_labels(report):
    labels = set()
    for finding in report.findings:
        code = finding.category.lower()
        if finding.classification == Status.SUSPECTED:
            labels.add("semantic_conflict" if code == "tone_conflict" else "ambiguity")
        if finding.classification == Status.PROVEN:
            labels.add("contradiction" if code in {"contradiction", "conditional_conflict", "priority_conflict"} else code)
    return labels


def _rate(numerator, denominator):
    return numerator / denominator if denominator else None


@dataclass
class Confusion:
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0

    def record(self, expected, predicted):
        if expected and predicted:
            self.tp += 1
        elif predicted:
            self.fp += 1
        elif expected:
            self.fn += 1
        else:
            self.tn += 1

    def metrics(self):
        return {
            **asdict(self), "precision": _rate(self.tp, self.tp + self.fp),
            "recall": _rate(self.tp, self.tp + self.fn),
            "f1_score": _rate(2 * self.tp, 2 * self.tp + self.fp + self.fn),
            "false_positive_rate": _rate(self.fp, self.fp + self.tn),
            "false_negative_rate": _rate(self.fn, self.fn + self.tp),
        }

    def with_intervals(self):
        return {**self.metrics(), "ci95": confusion_intervals(self.tp, self.fp, self.tn, self.fn)}


def _group(rows):
    prompts, categories, linguistic, verification = (Confusion() for _ in range(4))
    labels = {label: Confusion() for label in sorted(LABELS)}
    for row in rows:
        gold, actual = row["expected"], row["predicted"]
        prompts.record(bool(gold), bool(actual))
        for label, separate in labels.items():
            detector = linguistic if label in LINGUISTIC else verification
            for counter in (categories, detector, separate):
                counter.record(label in gold, label in actual)
    total = sum(row["total"] for row in rows)
    formal = sum(row["formal"] for row in rows)
    grounded = sum(row["grounded"] for row in rows)
    unknown = sum(row["unknown"] for row in rows)
    abstained = sum(row["abstained"] for row in rows)
    stable = sum(row["stable"] is True for row in rows)
    completed = sum(row["stable"] is not None for row in rows)
    latency = sorted(row["latency"] for row in rows)
    return {
        "prompts": len(rows), "prompt_level": prompts.with_intervals(), "category_level_micro": categories.with_intervals(),
        "linguistic_micro": linguistic.with_intervals(), "verification_micro": verification.with_intervals(),
        "per_category": {label: counts.with_intervals() for label, counts in labels.items()},
        "formal_instructions": formal, "total_instructions": total, "formal_coverage": _rate(formal, total),
        "unknown_instructions": unknown, "unknown_rate": _rate(unknown, total),
        "semantic_coverage": measured(grounded, total), "abstention_rate": measured(abstained, len(rows)),
        "whole_prompt_semantic_coverage": measured(sum(row["total"] > 0 and row["grounded"] == row["total"] for row in rows), len(rows)),
        "interpretation_reasons": dict(sorted(Counter(reason for row in rows for reason in row["reasons"]).items())),
        "instruction_ci95": {"formal_coverage": measured(formal, total)["ci95"], "unknown_rate": measured(unknown, total)["ci95"]},
        "stable_reports": stable, "completed_reports": completed, "stability_rate": _rate(stable, completed),
        "stability_ci95": measured(stable, completed)["ci95"],
        "latency_ms": {"p50": round(statistics.median(latency), 3) if latency else None,
                       "p95": round(latency[math.ceil(len(latency) * 0.95) - 1], 3) if latency else None},
    }


def evaluate(cases):
    rows, mismatches = [], []
    for case in cases:
        args = case["prompt"], case["language"]
        start = perf_counter_ns()
        report = analyze(*args)
        latency = (perf_counter_ns() - start) / 1_000_000
        repeated = analyze(*args)
        completed = report.summary.verification_status not in {"UNKNOWN", "PARTIAL"}
        stable = report.to_json() == repeated.to_json() if completed else None
        expected, predicted = set(case["labels"]), predicted_labels(report)
        rows.append({
            "language": case["language"], "expected": expected, "predicted": predicted,
            "total": report.summary.total_instructions, "formal": report.summary.formalized_instructions,
            "unknown": report.summary.unknown_instructions, "stable": stable, "latency": latency,
            "grounded": sum(item.semantic is not None and item.reason is None for item in report.instructions),
            "abstained": bool(not completed or report.unknown_instructions),
            "reasons": [item.reason for item in report.instructions if item.reason],
        })
        if expected != predicted:
            mismatches.append({"id": case["id"], "expected": sorted(expected), "predicted": sorted(predicted)})
    return {"groups": {"all": _group(rows), **{language: _group([row for row in rows if row["language"] == language])
                                             for language in LANGUAGES}}, "mismatches": mismatches}


def main():
    parser = argparse.ArgumentParser(description="Run the labeled prompt benchmark.")
    parser.add_argument("--split", choices=("all", "development", "holdout", "regression"), default="all")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    splits = ("development", "holdout", "regression") if args.split == "all" else (args.split,)
    output = {
        "engine_version": ENGINE_VERSION, "grammar_hash": GRAMMAR_HASH, "rules_hash": RULES_HASH,
        "environment": {"python": platform.python_version(), "system": platform.system(), "machine": platform.machine()},
        **{split: evaluate(load_cases(split)) for split in splits},
    }
    result = json.dumps(output, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result, end="")


if __name__ == "__main__":
    main()

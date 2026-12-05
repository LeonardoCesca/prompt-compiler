import json
from collections import Counter

from benchmarks.evaluate import LABELS, ROOT, Confusion, evaluate, load_cases
from prompt_compiler.reporting import GRAMMAR_HASH, RULES_HASH


def test_confusion_metrics_and_undefined_rates():
    confusion = Confusion()
    for expected, predicted in [(True, True), (True, True), (False, True), (False, False), (True, False)]:
        confusion.record(expected, predicted)
    assert confusion.metrics() == {
        "tp": 2, "fp": 1, "tn": 1, "fn": 1,
        "precision": 2 / 3, "recall": 2 / 3, "f1_score": 2 / 3,
        "false_positive_rate": 1 / 2, "false_negative_rate": 1 / 3,
    }
    assert Confusion().metrics()["precision"] is None


def test_benchmark_runs_on_annotated_corpus():
    cases = load_cases()
    results = evaluate(cases)["groups"]["all"]
    assert Counter(case["language"] for case in cases) == {"en": 32, "pt": 32}
    for key, expected_total in [("prompt_level", len(cases)), ("category_level_micro", len(cases) * len(LABELS))]:
        assert sum(results[key][cell] for cell in ("tp", "fp", "tn", "fn")) == expected_total
    assert results["formal_coverage"] == results["formal_instructions"] / results["total_instructions"]
    baseline = json.loads((ROOT / "baseline.json").read_text(encoding="utf-8"))["prompt_level"]
    assert results["prompt_level"]["tp"] >= baseline["tp"]
    assert results["prompt_level"]["fp"] <= baseline["fp"]


def test_regression_corpus_and_holdout_balance():
    assert evaluate(load_cases("regression"))["mismatches"] == []
    assert Counter(case["language"] for case in load_cases("holdout")) == {"en": 30, "pt": 30}


def test_published_snapshot_matches_grammar_and_rules():
    snapshot = json.loads((ROOT / "published.json").read_text(encoding="utf-8"))
    assert snapshot["grammar_hash"] == GRAMMAR_HASH
    assert snapshot["rules_hash"] == RULES_HASH
    assert snapshot["holdout"]["groups"]["all"]["prompts"] == len(load_cases("holdout"))

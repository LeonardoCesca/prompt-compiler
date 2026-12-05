from collections import Counter

from benchmark.run import LABELS, Confusion, evaluate, load_cases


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
    results = evaluate(cases)
    assert Counter(case["language"] for case in cases) == {"en": 32, "pt": 32}
    for key, expected_total in [("prompt_level", len(cases)), ("category_level_micro", len(cases) * len(LABELS))]:
        assert sum(results[key][cell] for cell in ("tp", "fp", "tn", "fn")) == expected_total
    assert results["formal_coverage"] == results["formal_clauses"] / results["total_clauses"]

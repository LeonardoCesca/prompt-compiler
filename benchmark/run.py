import json
from dataclasses import asdict, dataclass
from pathlib import Path

from prompt_compiler.engine import Report, analyze
from prompt_compiler.models import Status


LABELS = {"ambiguity", "semantic_conflict", "contradiction", "unreachable_condition"}


def load_cases() -> list[dict]:
    cases = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Benchmark case IDs must be unique.")
    for case in cases:
        if case["language"] not in {"en", "pt"} or set(case["labels"]) - LABELS:
            raise ValueError(f"Invalid benchmark annotation: {case['id']}")
    return cases


def predicted_labels(report: Report) -> set[str]:
    labels = set()
    if report.ambiguities:
        labels.add("ambiguity")
    if report.contradictions:
        labels.add("contradiction")
    for finding in report.findings:
        if finding.status is Status.SUSPECTED and finding.stage == "semantic":
            labels.add("semantic_conflict")
        elif finding.status is Status.PROVEN and finding.code == "unreachable_condition":
            labels.add("unreachable_condition")
    return labels


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


@dataclass
class Confusion:
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0

    def record(self, expected: bool, predicted: bool):
        if expected and predicted:
            self.tp += 1
        elif predicted:
            self.fp += 1
        elif expected:
            self.fn += 1
        else:
            self.tn += 1

    def metrics(self) -> dict:
        return {
            **asdict(self),
            "precision": _rate(self.tp, self.tp + self.fp),
            "recall": _rate(self.tp, self.tp + self.fn),
            "f1_score": _rate(2 * self.tp, 2 * self.tp + self.fp + self.fn),
            "false_positive_rate": _rate(self.fp, self.fp + self.tn),
            "false_negative_rate": _rate(self.fn, self.fn + self.tp),
        }


def evaluate(cases: list[dict]) -> dict:
    prompts, categories = Confusion(), Confusion()
    language_scores = {"en": Confusion(), "pt": Confusion()}
    parsed = total = 0
    mismatches = []
    for case in cases:
        report = analyze(case["prompt"], case["language"])
        expected, predicted = set(case["labels"]), predicted_labels(report)
        prompts.record(bool(expected), bool(predicted))
        language_scores[case["language"]].record(bool(expected), bool(predicted))
        for label in LABELS:
            categories.record(label in expected, label in predicted)
        parsed += len(report.formal_instructions)
        total += report.clause_count
        if expected != predicted:
            mismatches.append({"id": case["id"], "expected": sorted(expected), "predicted": sorted(predicted)})

    return {
        "prompts": len(cases),
        "prompt_level": prompts.metrics(),
        "category_level_micro": categories.metrics(),
        "prompt_level_by_language": {language: score.metrics() for language, score in language_scores.items()},
        "formal_coverage": _rate(parsed, total),
        "formal_clauses": parsed,
        "total_clauses": total,
        "mismatches": mismatches,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(load_cases()), indent=2))

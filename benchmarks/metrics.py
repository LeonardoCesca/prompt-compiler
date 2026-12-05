from math import sqrt

_Z95 = 1.959963984540054


def wilson95(successes: int, total: int) -> list[float] | None:
    """Two-sided Wilson score interval with no continuity correction."""
    if not total:
        return None
    proportion = successes / total
    offset = _Z95**2 / total
    center = (proportion + offset / 2) / (1 + offset)
    radius = _Z95 * sqrt((proportion * (1 - proportion) + offset / 4) / total) / (1 + offset)
    return [0 if not successes else max(0, center - radius),
            1 if successes == total else min(1, center + radius)]


def measured(successes: int, total: int) -> dict:
    return {"numerator": successes, "denominator": total, "value": successes / total if total else None,
            "ci95": wilson95(successes, total)}


def confusion_intervals(tp, fp, tn, fn):
    jaccard = wilson95(tp, tp + fp + fn)
    return {
        "precision": wilson95(tp, tp + fp),
        "recall": wilson95(tp, tp + fn),
        "f1_score": [2 * point / (1 + point) for point in jaccard] if jaccard else None,
        "false_positive_rate": wilson95(fp, fp + tn),
        "false_negative_rate": wilson95(fn, fn + tp),
    }

from unicodedata import normalize

import pytest

from prompt_compiler.engine import analyze


@pytest.mark.parametrize("variant", [
    "  IF   (A OR B),   EXECUTE C.\n  IF A, DO NOT EXECUTE C.",
    "1. If A or B, execute C.\n2. If A, do not execute C.",
    "If A, do not execute C. When A or B, execute C.",
    "If not (not A and not B), execute C. If not not A, do not execute C.",
    "Se A ou B, execute C. Quando A, não execute C.",
    normalize("NFD", "Se A ou B, execute C. Quando A, não execute C."),
])
def test_equivalent_surface_forms_preserve_the_verdict(variant):
    report = analyze(variant)
    finding, = report.findings
    assert report.summary.formal_coverage == 1
    assert finding.category == "CONDITIONAL_CONFLICT"
    assert finding.verification.context_witness["a"] is True
    for span in finding.evidence:
        assert span.text == variant[span.start:span.end]

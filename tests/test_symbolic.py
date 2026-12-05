from hashlib import sha256

import pytest

from prompt_compiler.engine import analyze
from prompt_compiler.evidence import Candidate, gate
from prompt_compiler.models import Status
from prompt_compiler.reasoning import ConstraintEvidence, Evidence
from prompt_compiler.reporting import Report
from prompt_compiler.scenario import inspect_scenario

CHAIN = "Se A, execute B.\nSe B, execute C.\nSe C, não execute D.\nSe A, execute D."


def test_transitive_chain_has_a_grounded_unsat_core_and_graph():
    report = analyze(CHAIN, "pt")
    finding, = report.findings
    assert finding.category == "CONDITIONAL_CONFLICT"
    assert finding.verification.context_witness == {"a": True}
    assert finding.verification.unsat_core == ("I001", "I002", "I003", "I004")
    assert "¬D" in finding.verification.constraints[2].expression
    assert len(finding.evidence) == 4
    assert {span.line for span in finding.evidence} == set(range(1, 5))
    assert any(edge.source == "response/b" and edge.target == "I002" for edge in report.logic_graph.edges)
    assert Report.model_validate_json(report.to_json()) == report
    assert report.metadata.input_hash == sha256(CHAIN.encode()).hexdigest()
    assert inspect_scenario(report, "response", {"a": True}).status == "UNSAT"
    assert inspect_scenario(report, "response", {"a": False}).status == "SAT"


@pytest.mark.parametrize(("pt", "en"), [
    ("Sempre retorne JSON.", "Always return JSON."),
    ("Nunca reporte erros sem evidências.", "Never report errors without evidence."),
    ("Se A e B, execute C.", "If A and B, execute C."),
    ("Se não A, execute C somente se B.", "If not A, execute C only if B."),
])
def test_bilingual_semantics(pt, en):
    parsed = [analyze(prompt, language).instructions[0].semantic.formula.structure()
              for prompt, language in [(pt, "pt"), (en, "en")]]
    assert parsed[0] == parsed[1]


@pytest.mark.parametrize("prompt", [
    "Sempre retorne JSON, exceto quando ocorrer um erro.\nQuando ocorrer um erro, retorne texto.",
    "Rule R1: Always return JSON. Rule R2: If A, return CSV. R2 overrides R1.",
    "Include links. May omit links. Should omit links.",
    "Scope summary:\nUse at most 30 words.\nScope body:\nUse at least 100 words.",
    "If A, execute B. If B, execute A.",
    "Execute B only if A. Assume not A.",
    "Assume not A. If A, execute B. Do not execute B.",
])
def test_sound_nonconflicting_interpretation(prompt):
    report = analyze(prompt)
    assert report.summary.formal_coverage == 1
    assert report.summary.proven_conflicts == 0


def test_scope_and_definition_are_explicit():
    report = analyze(
        "Reporte problemas relevantes. Considere relevante todo problema\n"
        "com severidade superior a 7.\nSe o problema for relevante, use pelo menos 500 palavras.\n"
        "Use no máximo 300 palavras.", "pt",
    )
    finding, = report.findings
    assert finding.category == "CONDITIONAL_CONFLICT"
    assert finding.verification.context_witness["property.problem.relevant"]
    assert "I002" in finding.instruction_ids
    assert "context.severity" in finding.verification.context_witness
    assert analyze("Reporte problemas relevantes.", "pt").findings[0].category == "UNDEFINED_CRITERION"


def test_real_numeric_context_with_exact_rational_witness():
    report = analyze(
        "Context load is real. Assume load > 0.5. Assume load < 0.75. "
        "If load > 0.6, execute A. If load < 0.7, do not execute A.", "en",
    )
    from fractions import Fraction

    finding, = report.findings
    value = Fraction(finding.verification.context_witness["load"])
    assert Fraction("0.6") < value < Fraction("0.7")
    assert set(finding.instruction_ids) == {"I001", "I002", "I003", "I004", "I005"}


def test_conditional_number_constraints_on_named_composed_context():
    report = analyze(
        "Se o relatório for crítico,\nutilize pelo menos 500 palavras.\n"
        "Se o relatório for público, utilize no máximo 300 palavras.", "pt",
    )
    finding, = report.findings
    assert finding.verification.context_witness == {"property.report.critical": True, "property.report.public": True}


def test_ambiguity_alternatives_and_equivalence_under_premises():
    prompt = "If A and B or C, execute D."
    report = analyze(prompt)
    finding, = report.findings
    assert finding.classification == Status.SUSPECTED
    assert finding.category == "FORMAL_AMBIGUITY"
    assert len(report.instructions[0].ast) == 2
    assert report.unknown_instructions == ("I001",)
    equivalent = analyze(f"Assume A. {prompt}")
    assert not equivalent.findings
    assert equivalent.summary.formal_coverage == 1


@pytest.mark.parametrize(("prompt", "category", "result"), [
    ("Execute at least 2 of [A,B,C]. Do not execute A. Do not execute B.", "CONTRADICTION", "UNSAT"),
    ("Rule R1: If A, execute B. Cover every context with [R1].", "COVERAGE_GAP", "SAT"),
    ("Assume A. Assume not A. If A, execute B.", "IMPOSSIBLE_CONTEXT", "UNSAT"),
    ("Rule R1: execute A. Rule R2: do not execute A. R1 overrides R2. R2 overrides R1.",
     "PRIORITY_CONFLICT", "UNSAT"),
])
def test_additional_mathematically_verified_findings(prompt, category, result):
    finding, = analyze(prompt).findings
    assert finding.classification == Status.PROVEN
    assert finding.category == category
    assert finding.verification.result == result


def test_gate_refuses_missing_or_wrong_formal_evidence():
    prompt = "Execute A."
    report = analyze(prompt)
    item, = report.instructions
    missing = Candidate("contradiction", Status.PROVEN, (item.id,), (item.source,), "x", "y")
    incorrect = Candidate(
        "contradiction", Status.PROVEN, (item.id,), (item.source,), "x", "y",
        proof=Evidence("SAT", (ConstraintEvidence(item.id, "A", "a"),)),
    )
    kept, suppressed = gate([missing, incorrect], prompt, {item.id: item})
    assert kept == ()
    assert len(suppressed) == 2


def test_timeout_is_unknown_and_never_proven():
    report = analyze(CHAIN, "pt", timeout_ms=0)
    assert report.summary.verification_status == "UNKNOWN"
    assert report.summary.proven_findings == 0
    assert report.findings[0].verification.reason == "timeout"


def test_examples_quotes_code_and_json_are_never_formalized():
    report = analyze('Use 4 words.\n> Use 8 words.\n~~~\nUse 8 words.\n~~~\n'
                     '{"instruction":"Use 8 words."}\nExamples:\nUse 8 words.')
    assert report.summary.formalized_instructions == 1
    assert report.summary.proven_conflicts == 0
    assert {part.reason for part in report.excluded} == {"quotation", "code", "json_contract", "example"}


def test_unresolved_premise_does_not_license_a_conflicting_context():
    report = analyze("Assume A and B cannot both hold. If A, execute C. If B, do not execute C.")
    assert report.summary.proven_conflicts == 0
    assert report.findings[0].verification.reason == "unresolved_premises"


def test_unfinished_multiline_condition_keeps_its_scope():
    report = analyze("Use 10 words.\nIf A\nUse 4 words.")
    assert report.summary.proven_conflicts == 0
    assert report.summary.unknown_instructions


def test_unsupported_priority_keeps_named_obligations_out_of_a_proof():
    report = analyze("Rule J: Use 4 words. Rule K: Use 20 words. J overrides K during office hours.")
    assert report.summary.proven_conflicts == 0
    assert report.summary.unknown_instructions

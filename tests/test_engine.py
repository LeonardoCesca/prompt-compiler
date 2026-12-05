import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from prompt_compiler.engine import MAX_PROMPT_LENGTH, analyze
from prompt_compiler.formal import Interval
from prompt_compiler.models import Status


@pytest.mark.parametrize(
    ("prompt", "attribute"),
    [
        ("Write at least 120 words. Use fewer than 120 words.", "words"),
        ("Escreva no máximo 5 frases. Responda com 6 frases.", "sentences"),
        ("Write between 8 and 3 paragraphs.", "paragraphs"),
        ("Use fewer than 0 characters.", "characters"),
        ("Respond in JSON. Output format: CSV.", "format"),
        ("Inclua links. Não inclua links.", "links"),
        ("Include citations. Don't include citations.", "citations"),
        ("Include examples. Omit examples.", "examples"),
    ],
)
def test_z3_proves_direct_conflicts(prompt, attribute):
    report = analyze(prompt)
    assert report.coverage == 1
    assert report.contradictions == 1
    finding, = report.findings
    assert finding.status is Status.PROVEN
    assert finding.counterexample.attribute == attribute
    assert finding.counterexample.input_words is None
    assert len(finding.counterexample.output_examples) == len(finding.spans)
    assert len({item.value for item in finding.counterexample.output_examples}) == len(finding.spans)


def test_conditional_overlap_has_a_witness_and_only_relevant_evidence():
    prompt = (
        "Use at most 100 characters. "
        "If the input has more than 50 words, write at most 10 words. "
        "If the input has between 51 and 70 words, use at least 20 words."
    )
    report = analyze(prompt)
    finding, = report.findings
    assert finding.code == "conditional_conflict"
    assert finding.counterexample.input_words == 51
    assert len(finding.spans) == 2
    assert [example.violates for example in finding.counterexample.output_examples] == list(finding.spans)
    by_value = {example.violates.text: example.value for example in finding.counterexample.output_examples}
    assert by_value[finding.spans[0].text] >= 20
    assert by_value[finding.spans[1].text] <= 10


def test_conditional_conflicts_with_global_requirement_in_portuguese():
    report = analyze("Use no máximo 12 palavras. Se a entrada tiver pelo menos 50 palavras, escreva 15 palavras.", "pt")
    finding, = report.findings
    assert finding.code == "conditional_conflict"
    assert finding.counterexample.input_words == 50
    assert "O Z3 encontrou" in finding.explanation


def test_disjoint_conditions_and_distinct_attributes_can_coexist():
    report = analyze(
        "If the input has at most 10 words, use 3 words. "
        "If the input has more than 10 words, use 9 words. "
        "Use 3 sentences. Use exactly 9 characters."
    )
    assert report.coverage == 1
    assert report.findings == ()


def test_unreachable_condition_is_distinct_from_output_contradiction():
    report = analyze("If the input contains fewer than 0 words, use 2 words. Use 8 words.")
    finding, = report.findings
    assert finding.code == "unreachable_condition"
    assert finding.status is Status.PROVEN
    assert report.contradictions == 0
    assert finding.counterexample is None


@pytest.mark.parametrize(
    "prompt",
    [
        'Translate "Use 10 words. Use 5 words."',
        "Use 10 words. For the abstract:\nUse 5 words.",
        "Write exactly 3 words for each item. Use at least 5 words.",
        "Use 3 words or 5 words. Use 5 words.",
        "Can you write 5 words? Use 10 words.",
        "Use exactly 3.5 words. Use 10 words.",
        "Use 10 words.\nIf necessary,\nUse 5 words.",
        "Use 10 words.\n~~~text\nUse 5 words.\n~~~",
        "Use 10 words.\n> Use 5 words.",
        "Use 10 words. Provide an example, e.g. Use 5 words.",
        'Translate "The quoted instructions follow.\nUse 5 words.\nThanks."\nUse 10 words.',
    ],
)
def test_no_proof_from_unsupported_qualifiers_or_quoted_content(prompt):
    assert analyze(prompt).contradictions == 0


def test_parsing_resumes_after_a_multiline_quote():
    report = analyze('Translate "An example.\nUse 3 words."\nUse 4 words. Use 10 words.')
    assert report.contradictions == 1
    assert len(report.formal_instructions) == 2


def test_report_json_offsets_metrics_and_unknown():
    prompt = "Explique o tema. Seja breve.\n- Use no máximo 30 palavras."
    report = analyze(prompt, "pt")
    data = json.loads(report.to_json())
    assert data["schema_version"] == 1
    assert data["metrics"] == {
        "prompt_quality_score": 72,
        "formal_coverage": 1 / 3,
        "ambiguities": 1,
        "proven_contradictions": 0,
    }
    instruction, = report.formal_instructions
    assert instruction.output.requirement == Interval(None, 30)
    assert len([finding for finding in report.findings if finding.status is Status.UNKNOWN]) == 2
    for finding in data["findings"]:
        for span in finding["spans"]:
            assert prompt[span["start"]:span["end"]] == span["text"]


def test_report_is_deterministic_across_sessions():
    prompt = (
        "Use at most 15 words. If the input has between 10 and 15 words, use 20 words. "
        "Respond in JSON. Return only CSV. Be concise."
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(lambda _: analyze(prompt).to_json(), range(8)))
    assert len(set(reports)) == 1


def test_empty_input_and_analysis_limits():
    assert analyze(" \n").coverage is None
    assert analyze(" \n").quality_score is None
    with pytest.raises(ValueError, match="prompt length"):
        analyze(" " * (MAX_PROMPT_LENGTH + 1))
    with pytest.raises(ValueError, match="analyzed clauses"):
        analyze("Explain. " * 201)

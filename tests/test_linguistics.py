import pytest

from prompt_compiler.linguistics import inspect_language
from prompt_compiler.models import Status
from prompt_compiler.source import split_clauses


@pytest.mark.parametrize(
    ("prompt", "language", "expected"),
    [
        ("Be concise. Include apples and pears or oranges.", "en",
         {"vague_language", "ambiguous_coordination"}),
        ("Seja breve. Se a entrada tiver 20 palavras.", "pt",
         {"vague_language", "incomplete_conditional"}),
        ("Como mencionado anteriormente, traduza {{text}}.", "pt",
         {"undefined_reference", "unresolved_placeholder"}),
        ("Use a formal tone. Use a casual tone.", "en", {"tone_conflict"}),
        ("Use um tom formal. Adote um tom informal.", "pt", {"tone_conflict"}),
        ("Use a formal tone.\nFor the appendix:\nUse a casual tone.", "en", set()),
        ('Translate "be concise" as shown in the glossary.', "en", set()),
        ("List three examples. Summarize them as shown above.", "en", set()),
        ("If necessary, then.", "en", {"incomplete_conditional"}),
        ("If needed write a second paragraph.", "en", set()),
        ("If the input has 5 words write 9 words.", "en", set()),
        ("Se a entrada tiver exatamente 8 palavras, use 15 palavras.", "pt", set()),
        ("If necessary,\nUse a formal tone.", "en", set()),
        ("Do not keep it brief.", "en", set()),
    ],
)
def test_linguistic_rules_and_original_offsets(prompt, language, expected):
    stages = inspect_language(split_clauses(prompt), language)
    findings = stages.lexical + stages.syntactic + stages.semantic
    assert {finding.code for finding in findings} == expected
    for finding in findings:
        assert finding.status is Status.SUSPECTED
        for span in finding.spans:
            assert span.text == prompt[span.start:span.end]


def test_clauses_preserve_bullets_quotes_and_offsets():
    prompt = 'Instructions:\r\n1. Translate "One. Two."\r\n2. Use 3 words.\r\n> Use 4 words.'
    clauses = split_clauses(prompt)
    assert [clause.source.text for clause in clauses] == ['Translate "One. Two."', "Use 3 words."]
    assert all(clause.global_scope for clause in clauses)
    assert all(prompt[c.source.start:c.source.end] == c.source.text for c in clauses)

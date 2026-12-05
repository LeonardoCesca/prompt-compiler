from hypothesis import given, settings
from hypothesis import strategies as st

from benchmarks.generated.scenarios import CONTEXT, DECISION, RULES, models, prompt_for, satisfies
from prompt_compiler.engine import analyze


@settings(max_examples=55, deadline=None, database=None, derandomize=True)
@given(rules=RULES, language=st.sampled_from(("en", "pt")))
def test_compiled_rules_against_an_independent_truth_table(rules, language):
    contexts = models(CONTEXT)
    decisions = models(DECISION)
    bad = [ctx for ctx in contexts if not any(satisfies(rules, ctx | output) for output in decisions)]
    report = analyze(prompt_for(rules, language), language)
    assert report.summary.formal_coverage == 1
    global_conflicts = [item for item in report.findings if item.category == "CONTRADICTION"]
    conditional = [item for item in report.findings if item.category == "CONDITIONAL_CONFLICT"]
    assert bool(global_conflicts) == (len(bad) == len(contexts))
    if not global_conflicts:
        assert bool(conditional) == bool(bad)
    for finding in conditional:
        witness = finding.verification.context_witness
        matching = [context for context in contexts if all(context[name.upper()] == value for name, value in witness.items())]
        assert matching
        assert all(context in bad for context in matching)


@settings(max_examples=45, deadline=None, database=None, derandomize=True)
@given(lo=st.integers(-7, 25), hi=st.integers(-7, 25))
def test_integer_intervals_against_the_nonnegative_domain(lo, hi):
    sentences = [
        f"Write at least {lo} words. Use at most {hi} words.",
        f"Escreva pelo menos {lo} palavras. Use no máximo {hi} palavras.",
    ]
    expected = max(0, lo) > hi
    for language, prompt in zip(("en", "pt"), sentences, strict=True):
        result = analyze(prompt, language)
        assert result.summary.formal_coverage == 1
        assert bool(result.summary.proven_conflicts) == expected

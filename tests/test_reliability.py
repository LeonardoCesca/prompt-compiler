
from itertools import product

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from benchmarks.metrics import confusion_intervals, measured, wilson95
from benchmarks.reliability.provenance import verify_public
from benchmarks.reliability.run import evaluation_corpora
from benchmarks.reliability.suite import REGRESSION_COUNTS, REGRESSION_SEED, run_task, tasks
from prompt_compiler.engine import MAX_PROMPT_LENGTH, PromptEncodingError, analyze
from prompt_compiler.repair import propose_repair


@pytest.mark.parametrize(
    ("language", "prompt"),
    [
        ("en", "If A, the crate holds at most 2 disks. If B, the crate holds exactly 3 distinct disks."),
        ("pt", "Se A, o cofre contém até dois bilhetes. Se B, o cofre contém exatamente três bilhetes distintos."),
    ],
)
def test_open_noun_cardinalities_project_across_guarded_constraints(language, prompt):
    report = analyze(prompt, language)
    assert report.unknown_instructions == ()
    finding, = report.findings
    assert finding.category == "CONDITIONAL_CONFLICT"
    assert finding.verification.context_witness == {"a": True, "b": True}
    assert any("cardinality.distinct" in formula and "cardinality.total" in formula
               for formula in finding.verification.assumptions)


@pytest.mark.parametrize(
    "prompt",
    [
        "The archive contains at most 2 forms. The museum contains 8 distinct forms.",
        "The archive contains at most 2 forms. The archive contains 8 distinct stamps.",
        "The archive contains exactly 7 total-items. The archive contains exactly 1 distinct total-items.",
        "Scope a:\nThe archive contains at most 2 forms.\nScope b:\nThe archive contains 8 distinct forms.",
    ],
)
def test_different_resources_and_duplicate_members_are_compatible(prompt):
    report = analyze(prompt)
    assert report.unknown_instructions == ()
    assert report.summary.proven_conflicts == 0


def test_zero_distinct_members_implies_empty_collection():
    report = analyze("The pool contains 2 tickets and contains exactly 0 distinct tickets.")
    assert report.summary.proven_conflicts == 1


@settings(max_examples=50, deadline=None, database=None, derandomize=True)
@given(language=st.sampled_from(("en", "pt")), total=st.integers(0, 4), distinct=st.integers(0, 4))
def test_nominal_cardinality_against_enumerated_collections(language, total, distinct):
    possible = any(len(set(items)) == distinct for items in product(range(4), repeat=total))
    if language == "en":
        prompt = f"The basket holds exactly {total} tokens. The basket holds exactly {distinct} distinct tokens."
    else:
        prompt = f"A cesta contém exatamente {total} fichas. A cesta contém exatamente {distinct} fichas distintas."
    report = analyze(prompt, language)
    assert not report.unknown_instructions
    assert report.summary.proven_conflicts == int(not possible)


def test_distinct_lexical_names_are_never_equated_by_a_guessed_stem():
    report = analyze("The tray contains 1 peg and contains 0 distinct pegs.")
    assert report.summary.proven_conflicts == 0


def test_unpaired_surrogate_is_rejected_before_tokenization():
    with pytest.raises(PromptEncodingError):
        analyze("Use 8 words.\ud800")


def test_numeric_correction_preserves_other_constraints_in_the_edited_clause():
    prompt = "Use exactly 4 sentences. The terminal holds at most 2 badges and holds exactly 5 distinct badges."
    report = analyze(prompt)
    repair = propose_repair(prompt, report, report.findings[0].id)
    assert repair.status == "VERIFIED"
    assert repair.corrected == (
        "Use exactly 4 sentences. The terminal holds at most 5 badges and holds exactly 5 distinct badges."
    )
    assert repair.preserved_instructions == 1
    assert not analyze(repair.corrected).findings


def test_correction_abstains_on_incomplete_or_stale_analysis():
    prompt = "Use at least 13 words. Use at most 8 words. Summarize the sources."
    report = analyze(prompt)
    assert propose_repair(prompt, report, report.findings[0].id).reason == "incomplete_analysis"
    assert propose_repair("Different prompt", report, report.findings[0].id).reason == "source_mismatch"
    stale = report.model_copy(update={"metadata": report.metadata.model_copy(update={"engine_version": "2.0.0"})})
    assert propose_repair(prompt, stale, report.findings[0].id).reason == "source_mismatch"


def test_correction_cannot_change_the_role_of_an_unaffected_symbol():
    prompt = "If R, execute X. If X, execute Y. If R, do not execute Y."
    report = analyze(prompt)
    finding = next(item for item in report.findings if item.category == "CONDITIONAL_CONFLICT")
    repair = propose_repair(prompt, report, finding.id)
    assert repair.status == "VERIFIED"
    assert "If R, execute X." in repair.corrected
    assert "If X, execute Y." in repair.corrected


def test_a_timed_out_correction_has_no_candidate():
    prompt = "Use at least 7 words. Use at most 1 words."
    report = analyze(prompt)
    repair = propose_repair(prompt, report, report.findings[0].id, timeout_ms=0)
    assert repair.status == "ABSTAINED"
    assert repair.corrected is None


def test_correction_at_input_limit_checks_an_alternative():
    requirements = "\nUse at least 100 words. Use at most 95 words. Include links."
    prompt = f"~~~text\n{'x' * (MAX_PROMPT_LENGTH - len(requirements) - 12)}\n~~~{requirements}"
    assert len(prompt) == MAX_PROMPT_LENGTH
    report = analyze(prompt)
    repaired = propose_repair(prompt, report, report.findings[0].id)
    assert repaired.status == "VERIFIED"
    assert "Use at least 95 words. Use at most 95 words." in repaired.corrected
    assert not analyze(repaired.corrected).findings


def test_finite_oracle_matrix_smoke():
    results = [run_task(task) for task in tasks(REGRESSION_COUNTS, seed_value=REGRESSION_SEED)]
    assert len(results) == sum(REGRESSION_COUNTS.values())
    assert all(result["success"] for result in results), next((r for r in results if not r["success"]), None)


@pytest.mark.parametrize("count", [8, 24, 64, 128])
def test_transitive_conflict_requires_the_entire_chain(count):
    lines = ["If A, execute stage_1."]
    lines.extend(f"If stage_{n}, execute stage_{n+1}." for n in range(1, count - 2))
    lines.extend([f"If stage_{count-2}, do not execute Z.", "If A, execute Z."])
    report = analyze("\n".join(lines))
    assert report.summary.formalized_instructions == count
    finding, = report.findings
    assert finding.category == "CONDITIONAL_CONFLICT"
    assert finding.verification.context_witness == {"a": True}
    assert finding.verification.unsat_core == tuple(f"I{i:03}" for i in range(1, count + 1))


def test_reviewed_corpora_and_confidence_intervals():
    public = verify_public()
    assert public["source_counts"] == {"prompts-chat": 80, "anthropic-bedrock-tutorial": 20}
    corpora = evaluation_corpora()
    assert len(corpora["independent"]) == len(corpora["public"]) == 100
    assert wilson95(0, 0) is None
    assert measured(0, 22)["ci95"][1] > 0.10
    assert confusion_intervals(36, 0, 22, 2)["precision"][0] < 0.95

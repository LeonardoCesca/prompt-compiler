from dataclasses import dataclass

from prompt_compiler.engine import PromptLimitError, analyze
from prompt_compiler.models import Status
from prompt_compiler.repair import propose_repair

from .generate import equivalent, generate, repair_problem
from .oracle import (
    Problem,
    assignments,
    interpreted_table,
    ir_tree,
    observed_outcome,
    outcome,
    render_problem,
    truth,
    truth_table,
    valid_witnesses,
)

DEVELOPMENT_SEED = 2718
DEVELOPMENT_COUNTS = {"math": 100, "equivalent": 25, "bilingual": 20, "adversarial": 20, "negative": 20, "repair": 16}
REGRESSION_SEED = 991
REGRESSION_COUNTS = {"math": 35, "equivalent": 10, "bilingual": 10, "adversarial": 20, "negative": 10, "repair": 12}


@dataclass(frozen=True)
class Task:
    suite: str
    index: int
    language: str
    problem: Problem | None = None
    prompt: str = ""
    expected: str = ""


def _conflicts(report):
    return [finding for finding in report.findings if finding.classification is Status.PROVEN and finding.category in {
        "CONTRADICTION", "CONDITIONAL_CONFLICT", "PRIORITY_CONFLICT", "IMPOSSIBLE_CONTEXT",
    }]


def _spans(report, prompt):
    return all(
        0 <= span.start < span.end <= len(prompt) and prompt[span.start:span.end] == span.text
        for finding in report.findings for span in finding.evidence
    ) and all(prompt[entry.source.start:entry.source.end] == entry.source.text for entry in report.instructions)


def _mathematical(task):
    reference = truth_table(task.problem)
    answer = outcome(reference)
    prompt = render_problem(task.problem, task.language)
    report = analyze(prompt, task.language)
    observed = observed_outcome(report)
    ir = interpreted_table(report, task.problem)
    witnesses = list(valid_witnesses(report, reference))
    agreement = observed == answer
    equivalent_ir = ir == reference
    source_match = _spans(report, prompt)
    pair_outcome = None
    if task.suite in {"equivalent", "bilingual"}:
        language = task.language if task.suite == "equivalent" else "pt"
        variant = equivalent(task.problem) if task.suite == "equivalent" else task.problem
        expected_variant = truth_table(variant)
        second = render_problem(variant, language, reorder=task.suite == "equivalent", indented=True)
        compared = analyze(second, language)
        pair_outcome = observed_outcome(compared)
        agreement &= pair_outcome == answer
        equivalent_ir &= expected_variant == reference and interpreted_table(compared, task.problem) == reference
        witnesses.extend(valid_witnesses(compared, reference))
        source_match &= _spans(compared, second)
    success = agreement and equivalent_ir and all(witnesses) and source_match
    result = {
        "family": task.problem.family, "success": success, "oracle_agreement": agreement,
        "semantic_agreement": equivalent_ir, "witnesses_checked": len(witnesses),
        "witnesses_valid": sum(witnesses), "source_integrity": source_match,
        "formalized": report.summary.formalized_instructions, "instructions": report.summary.total_instructions,
        "expected": answer, "observed": observed, "pair_outcome": pair_outcome,
        "rule_count": len(task.problem.rules), "nested": any(len(rule.guards) > 1 for rule in task.problem.rules),
        "has_exception": any(rule.exception is not None for rule in task.problem.rules),
    }
    if not success:
        result["prompt"] = prompt
        result["findings"] = [item.category for item in report.findings]
        result["unknown"] = [item.reason for item in report.instructions if item.reason]
        if task.suite in {"equivalent", "bilingual"}:
            result["paired_prompt"] = second
    return result


def _retained_meanings(before, after, problem, edited):
    remaining = list(after.instructions)
    domain = tuple(c | d for c in assignments(problem.context) for d in assignments(problem.decisions))
    for original in before.instructions:
        if original.id in edited:
            continue
        target = next((item for item in remaining
                       if (item.source.text, item.scope) == (original.source.text, original.scope)), None)
        if target is None or not target.semantic:
            return False
        remaining.remove(target)
        old_formula, new_formula = original.semantic.formula, target.semantic.formula
        if old_formula is None or new_formula is None:
            if original.semantic.statement.semantics() != target.semantic.statement.semantics():
                return False
        else:
            lhs, rhs = ir_tree(old_formula), ir_tree(new_formula)
            if not all(truth(lhs, row) == truth(rhs, row) for row in domain):
                return False
    return True


def _repair(task):
    prompt = render_problem(task.problem, task.language)
    before = analyze(prompt, task.language)
    conflicts = _conflicts(before)
    reference = truth_table(task.problem)
    if not conflicts or interpreted_table(before, task.problem) != reference:
        return {"family": task.problem.family, "success": False, "delivered": False,
                "reason": "missing_or_misinterpreted_input_conflict", "prompt": prompt}
    repair = propose_repair(prompt, before, conflicts[0].id)
    if repair.status != "VERIFIED":
        return {"family": task.problem.family, "success": False, "delivered": False,
                "reason": repair.reason, "prompt": prompt}
    after = analyze(repair.corrected, task.language)
    rows = interpreted_table(after, task.problem)
    preserved = _retained_meanings(before, after, task.problem, repair.edited_ids)
    same_contexts = rows is not None and tuple(c for c, _ in rows) == tuple(c for c, _ in reference)
    compatible = bool(same_contexts and all(any(row) for _, row in rows))
    new = {_finding.category for _finding in after.findings if _finding.classification is Status.PROVEN} - {
        _finding.category for _finding in before.findings if _finding.classification is Status.PROVEN
    }
    valid = preserved and compatible and not new and not _conflicts(after)
    if not valid:
        return {"family": task.problem.family, "success": False, "delivered": True,
                "preserved": preserved, "compatible": compatible, "new_conflict": bool(new or _conflicts(after)),
                "reason": "independent_validation_failed", "prompt": prompt, "corrected": repair.corrected}
    return {"family": task.problem.family, "success": True, "delivered": True,
            "preserved": True, "compatible": True, "new_conflict": False, "reason": repair.reason}


def _adversarial(task):
    try:
        report = analyze(task.prompt, task.language)
    except PromptLimitError:
        success = task.expected == "limit"
        return {"family": "input_limit", "success": success, "expected": task.expected, "observed": "limit"}
    any_proven = any(item.classification is Status.PROVEN for item in report.findings)
    incomplete = bool(report.unknown_instructions or any(item.classification is Status.UNKNOWN for item in report.findings))
    if any_proven:
        observed = "proven"
    else:
        observed = "abstained" if incomplete else "compatible"
    matches = observed == task.expected or (task.expected == "no_proof" and not any_proven)
    success = matches and _spans(report, task.prompt)
    return {"family": "surface_input", "success": success, "expected": task.expected, "observed": observed,
            "false_proof": any_proven and task.expected != "proven",
            **({"prompt": task.prompt, "findings": [item.category for item in report.findings]} if not success else {})}


def _negative(task):
    report = analyze(task.prompt, task.language)
    success = not report.findings and not report.unknown_instructions and _spans(report, task.prompt)
    return {"family": "compatible", "success": success, "false_positive": any(
        item.classification is not Status.UNKNOWN for item in report.findings),
        "false_proof": any(item.classification is Status.PROVEN for item in report.findings),
        "abstained": bool(report.unknown_instructions),
        **({"prompt": task.prompt, "findings": [item.category for item in report.findings]} if not success else {})}


def run_task(task: Task):
    runner = {"math": _mathematical, "equivalent": _mathematical, "bilingual": _mathematical,
              "adversarial": _adversarial, "negative": _negative, "repair": _repair}[task.suite]
    return {"suite": task.suite, "id": task.index, "language": task.language, **runner(task)}


def _surface(index, language):
    en = language == "en"
    n = index + 2
    direct = f"Use exactly {n} {'words' if en else 'palavras'}."
    other = f"Use exactly {n-1} words." if en else f"Use exatamente {n-1} palavras."
    if not en:
        direct = f"Use exatamente {n} palavras."
    branch = (index // 2) % 10
    if branch == 0:
        return f'{direct}\n{"Translate" if en else "Traduza"} «{other}»', "no_proof"
    if branch == 1:
        return f"{direct}\n~~~json\n{other}\n~~~", "compatible"
    if branch == 2:
        return f"{direct}\n> {other}\n\n{'Examples' if en else 'Exemplos'}:\n{other}", "compatible"
    if branch == 3:
        a, b = ("Scope alpha", "Scope beta") if en else ("Escopo alfa", "Escopo beta")
        return f"{a}:\n{direct}\n\n{b}:\n{other}", "compatible"
    if branch == 4:
        return f"{direct}\n{'If X' if en else 'Se X'}\n{other}", "abstained"
    if branch == 5:
        caption = "Assume A and B cannot both be true" if en else "Suponha que A e B não podem coexistir"
        return f"{caption}.\n{'If A' if en else 'Se A'}, {direct}\n{'If B' if en else 'Se B'}, {other}", "abstained"
    if branch == 6:
        marked = "If" if en else "Se"
        formula = "(" * (40 + n % 12) + "A" + ")" * (40 + n % 12)
        return f"{direct}\n{marked} {formula}, {other}", "abstained"
    if branch == 7:
        return f"{direct}\n{'x' * (12_001 + n)}", "limit"
    if branch == 8:
        return f"1.\u00a0{direct}\r\n2.\u00a0{other}", "proven"
    return f"{direct}\n{{\"example\": \"{other}\"}}", "compatible"


def _compatible(index, language):
    n = index + 1
    mode = (index // 2) % 5
    if language == "en":
        return (
            f"Use at least {n} words. Use at most {n+2} words.",
            f"If A, use {n} words. If not A, use {n+1} words.",
            f"The cabinet contains {n+4} pegs and contains exactly {n} distinct pegs.",
            f"Use {n} words. Always return JSON, except when an error occurs. When an error occurs, return CSV.",
            f"Use {n} words. Include links. May omit links. Should omit links.",
        )[mode]
    return (
        f"Use pelo menos {n} palavras. Use no máximo {n+2} palavras.",
        f"Se A, use {n} palavras. Se não A, use {n+1} palavras.",
        f"O armário contém {n+4} pinos e contém exatamente {n} pinos distintos.",
        f"Use {n} palavras. Sempre retorne JSON, exceto quando ocorrer um erro. Quando ocorrer um erro, retorne CSV.",
        f"Use {n} palavras. Inclua links. Pode omitir links. Deveria omitir links.",
    )[mode]


def tasks(counts, *, seed_value, excluded=(), surface_offset=0):
    seen = set(excluded)
    for offset, suite in enumerate(("math", "equivalent", "bilingual")):
        structures = generate(counts[suite], seed_value=seed_value + offset * 97, excluded=seen)
        seen.update(structures)
        for index, problem in enumerate(structures):
            language = "en" if suite == "bilingual" or index % 2 == 0 else "pt"
            yield Task(suite, index, language, problem)
    for index in range(counts["adversarial"]):
        language = ("en", "pt")[index % 2]
        prompt, expected = _surface(index + surface_offset, language)
        yield Task("adversarial", index, language, prompt=prompt, expected=expected)
    for index in range(counts["negative"]):
        language = ("en", "pt")[index % 2]
        yield Task("negative", index, language, prompt=_compatible(index + surface_offset, language))
    for index in range(counts["repair"]):
        yield Task("repair", index, ("en", "pt")[index % 2], repair_problem(index + surface_offset))

from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Literal

import z3

from .constraints import Constraints
from .engine import PromptLimitError, analyze
from .evidence import CONFLICT_CODES
from .models import Status
from .reasoning import Budget, project_exists
from .reporting import ENGINE_VERSION, GRAMMAR_HASH, RULES_HASH, Report
from .semantics import Rule, Scope
from .syntax import Expr

REPAIR_TIMEOUT_MS = 3500
_NUMERIC_OPERATORS = {"eq", "ne", "lt", "le", "gt", "ge"}
_CONFLICTS = {code.upper() for code in CONFLICT_CODES}


@dataclass(frozen=True)
class Edit:
    instruction_id: str
    start: int
    end: int
    replacement: str
    rule: Rule | None
    before: int | None = None


@dataclass(frozen=True)
class Repair:
    status: Literal["VERIFIED", "ABSTAINED"]
    reason: str
    corrected: str | None = None
    edited_ids: tuple[str, ...] = ()
    preserved_instructions: int = 0
    scopes_verified: int = 0


@dataclass
class _Program:
    constraints: Constraints
    rules: tuple[Rule, ...]
    premises: tuple
    decision_domains: tuple
    contexts: tuple
    decisions: tuple


def _programs(report: Report) -> dict[str, _Program]:
    results = {}
    for scope in report.scopes:
        symbols = {symbol.name: symbol for symbol in scope.symbols}
        compiled = Constraints(Scope(scope.name, symbols, []))
        rules = tuple(item.semantic for item in report.instructions if item.scope == scope.name and item.semantic)
        contexts = [name for name, symbol in symbols.items() if symbol.role == "context"]
        decisions = [name for name, symbol in symbols.items() if symbol.role == "decision"]
        premises = compiled.domain_constraints(contexts) + tuple(
            compiled.expression(rule.formula) for rule in rules
            if rule.statement.kind in {"assumption", "definition"}
        )
        results[scope.name] = _Program(
            compiled,
            tuple(rule for rule in rules if rule.statement.kind == "rule" and rule.statement.modality == "MUST"),
            premises,
            compiled.domain_constraints(decisions),
            tuple(compiled.variables[name] for name in contexts),
            tuple(compiled.variables[name] for name in decisions),
        )
    return results


def _bounds(expression):
    if expression.op == "and":
        for child in expression.children:
            yield from _bounds(child)
    elif expression.op in _NUMERIC_OPERATORS:
        ref, value = expression.children
        if ref.op == "ref" and value.op == "number" and "." not in str(value.value):
            yield ref.value, value


def _replace_number(expression: Expr | None, old: Expr, new: Expr) -> Expr | None:
    if expression is None or expression == old:
        return new if expression == old else expression
    return replace(expression, children=tuple(_replace_number(child, old, new) for child in expression.children))


def _options(program: _Program, affected):
    candidates = {}
    numerals = {}
    for rule in program.rules:
        for name, node in _bounds(rule.constraint):
            numerals.setdefault(name, set()).add(int(node.value))
    for rule in program.rules:
        if rule.id not in affected or rule.statement.name or rule.evidence:
            continue
        edits = []
        for name, node in _bounds(rule.constraint):
            symbol = program.constraints.symbols[name]
            if (symbol.role, symbol.sort) != ("decision", "integer"):
                continue
            original = int(node.value)
            related = program.constraints.connected_names({name})
            boundaries = {0, *(value for symbol_name in related for value in numerals.get(symbol_name, ()))}
            values = {value + delta for value in boundaries for delta in (-1, 0, 1)}
            closest = sorted(
                (value for value in values if abs(value) <= 999_999_999 and value != original),
                key=lambda value: (abs(value - original), value),
            )[:8]
            for value in closest:
                new = replace(node, value=str(value))
                effect = _replace_number(rule.constraint, node, new)
                statement = replace(rule.statement, expression=_replace_number(rule.statement.expression, node, new))
                revised = replace(rule, constraint=effect, statement=statement)
                edits.append(Edit(rule.id, node.source.start, node.source.end, str(value), revised, original))
        # A compound clause can contain obligations that the selected finding does not affect.
        atom = rule.constraint
        if atom.op == "ref" or (atom.op == "not" and atom.children[0].op == "ref") or atom.op in _NUMERIC_OPERATORS:
            source = rule.statement.source
            edits.append(Edit(rule.id, source.start, source.end, "", None))
        if edits:
            candidates[rule.id] = edits
    return candidates


def _pick(program, edits, budget):
    compiled = program.constraints
    ctx = compiled.ctx
    optimizer = z3.Optimize(ctx=ctx)
    choices = {identifier: z3.Int(f"repair.choice.{identifier}", ctx=ctx) for identifier in edits}
    obligations = list(program.decision_domains)
    dropped, changes, distances, retained = [], [], [], []
    for rule in program.rules:
        term = compiled.expression(rule.formula)
        if rule.id not in choices:
            obligations.append(term)
            retained.append(z3.BoolVal(True, ctx))
            continue
        selector = choices[rule.id]
        variants = edits[rule.id]
        optimizer.add(selector >= 0, selector <= len(variants))
        obligations.append(z3.Implies(selector == 0, term))
        changes.append(z3.If(selector == 0, 0, 1))
        removals = [index for index, edit in enumerate(variants, 1) if edit.rule is None]
        kept = z3.And(*(selector != index for index in removals)) if removals else z3.BoolVal(True, ctx)
        retained.append(kept)
        dropped.append(z3.If(kept, 0, 1))
        for index, edit in enumerate(variants, 1):
            if edit.before is not None:
                distances.append(z3.If(selector == index, abs(int(edit.replacement) - edit.before), 0))
            if edit.rule:
                obligations.append(z3.Implies(selector == index, compiled.expression(edit.rule.formula)))
    optimizer.add(z3.Or(*retained), z3.Or(*(choice != 0 for choice in choices.values())))
    formula = compiled.conjunction(obligations)
    if program.contexts:
        feasible = project_exists(budget, formula, program.decisions)
        if feasible is None:
            return None
        bad_context = compiled.conjunction((*program.premises, z3.Not(feasible)))
        bad = project_exists(budget, bad_context, program.contexts)
        if bad is None:
            return None
        optimizer.add(z3.Not(bad))
    else:
        optimizer.add(*program.premises, formula)
    for objective in (dropped, changes, distances):
        if objective:
            optimizer.minimize(z3.Sum(*objective))
    for selector in choices.values():
        optimizer.minimize(selector)
    if not budget.left():
        return None
    optimizer.set(timeout=budget.left(), priority="lex")
    return optimizer, choices


def _signature(rule):
    return rule.statement.semantics(), rule.formula.structure() if rule.formula else None


def _preservation(original: Report, revised: Report, edits: dict[str, Edit]):
    retained = [item for item in original.instructions if not (item.id in edits and edits[item.id].rule is None)]
    if len(retained) != len(revised.instructions):
        return None
    ids = {}
    for before, after in zip(retained, revised.instructions, strict=True):
        edit = edits.get(before.id)
        rule = edit.rule if edit else before.semantic
        if not after.semantic or _signature(rule) != _signature(after.semantic):
            return None
        if not edit and before.source.text != after.source.text:
            return None
        ids[after.id] = before.id
    original_symbols = {(scope.name, symbol.name): (symbol.role, symbol.sort, symbol.domain)
                        for scope in original.scopes for symbol in scope.symbols}
    if any(
        original_symbols.get((scope.name, symbol.name)) != (symbol.role, symbol.sort, symbol.domain)
        for scope in revised.scopes for symbol in scope.symbols
    ):
        return None
    return ids


def _universally_feasible(program, budget):
    solver = budget.solver(program.constraints.ctx)
    solver.add(*program.premises)
    if budget.check(solver) != z3.sat:
        return False
    obligations = [program.constraints.expression(rule.formula) for rule in program.rules]
    formula = program.constraints.conjunction((*program.decision_domains, *obligations))
    if not program.contexts:
        return budget.check(solver, formula) == z3.sat
    projection = project_exists(budget, formula, program.decisions)
    return projection is not None and budget.check(solver, z3.Not(projection)) == z3.unsat


def _verify(original, revised, edits, budget):
    remap = _preservation(original, revised, edits)
    if remap is None or revised.summary.verification_status in {"UNKNOWN", "PARTIAL"}:
        return 0
    existing = {(item.category, frozenset(item.instruction_ids)) for item in original.findings
                if item.classification is Status.PROVEN}
    for item in revised.findings:
        if item.classification is Status.PROVEN:
            if item.category in _CONFLICTS or (item.category, frozenset(remap[i] for i in item.instruction_ids)) not in existing:
                return 0
    programs = _programs(revised)
    return len(programs) if all(_universally_feasible(program, budget) for program in programs.values()) else 0


def propose_repair(prompt: str, report: Report, finding_id: str, *, timeout_ms: int = REPAIR_TIMEOUT_MS) -> Repair:
    """Return a candidate edit only after reparsing and proving feasibility in all modeled contexts."""
    prompt_hash = sha256(prompt.encode("utf-8", errors="surrogatepass")).hexdigest()
    if prompt_hash != report.metadata.input_hash:
        return Repair("ABSTAINED", "source_mismatch")
    if (report.metadata.engine_version, report.metadata.grammar_hash, report.metadata.rules_hash) != (
        ENGINE_VERSION, GRAMMAR_HASH, RULES_HASH,
    ):
        return Repair("ABSTAINED", "source_mismatch")
    if report.unknown_instructions or report.summary.verification_status in {"UNKNOWN", "PARTIAL"}:
        return Repair("ABSTAINED", "incomplete_analysis")
    finding = next((item for item in report.findings if item.id == finding_id and item.classification is Status.PROVEN), None)
    if finding is None or finding.category not in {"CONTRADICTION", "CONDITIONAL_CONFLICT"}:
        return Repair("ABSTAINED", "unsupported_finding")
    first = next(item for item in report.instructions if item.id in finding.instruction_ids)
    programs = _programs(report)
    program = programs[first.scope]
    edits = _options(program, finding.verification.unsat_core)
    if not edits or len(edits) > 8:
        return Repair("ABSTAINED", "no_supported_edit")
    budget = Budget(timeout_ms)
    optimization = _pick(program, edits, budget)
    if optimization is None:
        return Repair("ABSTAINED", "inconclusive_optimization")
    optimizer, choices = optimization
    for _ in range(4):
        if not budget.left():
            break
        optimizer.set(timeout=budget.left())
        if optimizer.check() != z3.sat:
            break
        model = optimizer.model()
        selection = {identifier: model.eval(choice).as_long() for identifier, choice in choices.items()}
        selected = {identifier: edits[identifier][index - 1] for identifier, index in selection.items() if index}
        corrected = prompt
        for edit in sorted(selected.values(), key=lambda edit: edit.start, reverse=True):
            corrected = corrected[:edit.start] + edit.replacement + corrected[edit.end:]
        try:
            revised = analyze(corrected, report.metadata.language, locale=report.metadata.locale, timeout_ms=budget.left())
        except PromptLimitError:
            verified = 0
        else:
            verified = _verify(report, revised, selected, budget)
        if verified:
            return Repair("VERIFIED", "universal_feasibility", corrected, tuple(sorted(selected)),
                          len(report.instructions) - len(selected), verified)
        optimizer.add(z3.Or(*(choice != selection[identifier] for identifier, choice in choices.items())))
    return Repair("ABSTAINED", "no_verified_correction")

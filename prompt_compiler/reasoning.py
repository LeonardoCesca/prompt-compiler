import re
from dataclasses import dataclass, field, replace
from time import monotonic
from typing import Literal

import z3

from .constraints import Constraints
from .semantics import Rule, Scope
from .syntax import Expr, combine, negate, references

SOLVER_TIMEOUT_MS = 2500
SOLVER_RESOURCE_LIMIT = 150_000
_PREMISE = re.compile(r"^(?:assume|define|consider|assuma|suponha|presuma|defina|considere)\b", re.I)
_PRIORITY = re.compile(r"\b(?:overrides|takes priority over|tem prioridade sobre|prevalece sobre|sobrepõe-se a)\b", re.I)


@dataclass(frozen=True)
class ConstraintEvidence:
    instruction_id: str
    expression: str
    smt: str


@dataclass(frozen=True)
class Evidence:
    result: Literal["SAT", "UNSAT", "UNKNOWN"]
    constraints: tuple[ConstraintEvidence, ...] = ()
    assumptions: tuple[str, ...] = ()
    context_witness: dict[str, bool | int | str] | None = None
    decision_model: dict[str, bool | int | str] | None = None
    reason: str | None = None
    method: str = "z3"
    unsat_core: tuple[str, ...] = ()


@dataclass(frozen=True)
class Verdict:
    code: str
    ids: tuple[str, ...]
    proof: Evidence


@dataclass
class CheckedScope:
    scope: Scope
    rules: dict[str, Rule] = field(default_factory=dict)
    verdicts: list[Verdict] = field(default_factory=list)
    checks: list[Evidence] = field(default_factory=list)
    observations: list[tuple[str, ...]] = field(default_factory=list)


class Budget:
    def __init__(self, timeout_ms=SOLVER_TIMEOUT_MS):
        self.deadline = monotonic() + timeout_ms / 1000

    def left(self):
        return max(0, int(1000 * (self.deadline - monotonic())))

    def solver(self, context):
        solver = z3.Solver(ctx=context)
        solver.set(rlimit=SOLVER_RESOURCE_LIMIT, random_seed=0)
        return solver

    def check(self, solver, *assumptions):
        remaining = self.left()
        if not remaining:
            return z3.unknown
        solver.set(timeout=remaining)
        return solver.check(*assumptions)

    def reason(self, solver):
        return "timeout" if not self.left() else solver.reason_unknown() or "inconclusive"


def mathematical(node: Expr) -> str:
    if node.op == "ref":
        name = str(node.value)
        return name.upper() if len(name) == 1 else name
    if node.op in {"number", "enum", "boolean"}:
        return str(node.value)
    children = [mathematical(child) for child in node.children]
    if node.op == "not":
        return f"¬{children[0]}"
    if node.op == "sum":
        return f"cardinality({children[0]})"
    if node.op == "finite_set":
        return "{" + ", ".join(children) + "}"
    operators = {"and": "∧", "or": "∨", "implies": "→", "iff": "↔",
                 "ge": "≥", "le": "≤", "lt": "<", "gt": ">", "eq": "=", "ne": "≠"}
    return "(" + f" {operators[node.op]} ".join(children) + ")"


def _core(budget, solver, formulas, fixed=()):
    tags = [z3.FreshBool(f"track_{identifier}", ctx=solver.ctx) for identifier, _ in formulas]
    solver.add(*(z3.Implies(tag, expression) for tag, (_, expression) in zip(tags, formulas, strict=True)))
    result = budget.check(solver, *fixed, *tags)
    if result != z3.unsat:
        return result, ()
    selected = set(solver.unsat_core())
    indexes = [index for index, tag in enumerate(tags) if tag in selected]
    for index in tuple(indexes):
        other = [tags[pos] for pos in indexes if pos != index]
        if budget.check(solver, *fixed, *other) == z3.unsat:
            indexes.remove(index)
    return result, tuple(formulas[index][0] for index in indexes)


def project_exists(budget: Budget, formula, variables):
    """Eliminate a bounded list of symbols, or abstain if the goal remains quantified."""
    if not variables:
        return formula
    if not budget.left():
        return None
    context = formula.ctx
    goal = z3.Goal(ctx=context)
    goal.add(z3.Exists(variables, formula))
    try:
        reduced = z3.TryFor(z3.Tactic("qe", ctx=context), max(1, budget.left()))(goal)
    except z3.Z3Exception:
        return None
    if len(reduced) != 1:
        return None
    result = reduced[0].as_expr()
    pending = [result]
    seen = set()
    while pending:
        node = pending.pop()
        if node.get_id() in seen:
            continue
        seen.add(node.get_id())
        if z3.is_quantifier(node):
            return None
        pending.extend(node.children())
    return result


class _Reasoner:
    def __init__(self, scope: Scope, budget: Budget):
        self.compiled = Constraints(scope)
        self.budget = budget
        self.result = CheckedScope(scope)
        self.ctx = self.compiled.ctx
        self.domains = self.compiled.domain_constraints()
        self.terms = {}
        self.unresolved_premises = ()
        for item in scope.interpretations:
            for rule in item.options:
                if rule.formula:
                    self._formula(rule)

    def solver(self, *formulas):
        solver = self.budget.solver(self.ctx)
        solver.add(*formulas)
        return solver

    def _inconclusive(self, ids, reason):
        ids = tuple(sorted(set(ids)))
        if ids:
            proof = Evidence("UNKNOWN", reason=reason)
            self.result.verdicts.append(Verdict("verification_incomplete", ids, proof))

    def _formula(self, rule):
        if rule not in self.terms:
            self.terms[rule] = self.compiled.expression(rule.formula)
        return self.terms[rule]

    def _material(self, ids, context=None, assumptions=(), core=None):
        lines, citations, declarations = [], set(ids), set()
        for identifier in ids:
            rule = self.result.rules[identifier]
            expression = rule.formula
            if expression:
                lines.append(ConstraintEvidence(identifier, mathematical(expression), self._formula(rule).sexpr()))
                for name in references(expression):
                    declarations.update(self.result.scope.symbols[name].declared_by)
            citations.update(rule.evidence)
        citations.update(declarations)
        used = {name for identifier in ids if self.result.rules[identifier].formula
                for name in references(self.result.rules[identifier].formula)}
        domain = tuple(term.sexpr() for term in self.compiled.domain_constraints(used))
        # Overrides can alter the compiled guard, so retain the actual priority edge and its origin.
        for identifier in sorted(citations - set(ids)):
            rule = self.result.rules.get(identifier)
            if rule and rule.statement.kind == "priority":
                statement = rule.statement
                lines.append(ConstraintEvidence(
                    identifier, f"{statement.name} ≻ {statement.target}",
                    f"(> rank.{statement.name} rank.{statement.target})",
                ))
        return tuple(sorted(citations)), Evidence(
            "UNSAT", tuple(sorted(lines, key=lambda line: line.instruction_id)),
            domain + tuple(assumptions), context, unsat_core=tuple(ids if core is None else core),
        )

    def _resolve_ambiguity(self, interpretation, premises):
        options = interpretation.options
        if len(options) < 2:
            return options[0] if options else None
        first = options[0]
        if any(option.formula is None for option in options):
            interpretation.reason = "multiple_interpretations"
            return None
        solver = self.solver(*self.domains, *premises)
        original = self._formula(first)
        for option in options[1:]:
            other = self._formula(option)
            result = self.budget.check(solver, original != other)
            if result == z3.unknown:
                interpretation.reason = "inconclusive_interpretation"
                return None
            if result == z3.sat:
                interpretation.reason = "multiple_interpretations"
                names = references(first.formula) | references(option.formula)
                context_names = {name for name in names if self.result.scope.symbols[name].role == "context"}
                context_model = self.compiled.values(solver.model(), context_names)
                decision_model = self.compiled.values(solver.model(), names - context_names)
                lines = tuple(ConstraintEvidence(first.id, mathematical(rule.formula), self._formula(rule).sexpr())
                              for rule in (first, option))
                proof = Evidence("SAT", lines, context_witness=context_model, decision_model=decision_model)
                self.result.verdicts.append(Verdict("formal_ambiguity", (first.id,), proof))
                return None
        return first

    def _resolve_priorities(self):
        rules = self.result.rules
        items = self.result.scope.interpretations
        by_id = {item.entry.id: item for item in items}
        named: dict[str, list[str]] = {}
        for item in items:
            for name in {option.name for option in item.entry.parsed.alternatives if option.kind == "rule" and option.name}:
                named.setdefault(name, []).append(item.entry.id)
        conflicts = {identifier for ids in named.values() if len(ids) > 1 for identifier in ids}
        for identifier in sorted(conflicts):
            by_id[identifier].reason = "duplicate_rule"
            rules.pop(identifier, None)
        priorities = [rule for rule in rules.values() if rule.statement.kind == "priority"]
        incoming: dict[str, list[tuple[str, str]]] = {}
        ranks = {name: z3.Int(f"rank.{name}", ctx=self.ctx) for name in sorted(named)}
        logical, raw = [], {}
        disabled = set()
        opaque = [item for item in items if item.reason and _PRIORITY.search(item.entry.clause.visible)]
        if opaque:
            disabled.update(identifier for ids in named.values() for identifier in ids)
            for item in opaque:
                item.reason = "unresolved_priority"
        for priority in priorities:
            high, low = priority.statement.name, priority.statement.target
            higher, lower = named.get(high, []), named.get(low, [])
            if (len(higher) != 1 or len(lower) != 1 or higher[0] not in rules or lower[0] not in rules
                    or any(rules[identifier].statement.modality != "MUST" for identifier in higher + lower)):
                by_id[priority.id].reason = "unresolved_priority"
                disabled.update(lower)
                rules.pop(priority.id, None)
                continue
            incoming.setdefault(lower[0], []).append((higher[0], priority.id))
            expression = ranks[high] > ranks[low]
            logical.append((priority.id, expression))
            raw[priority.id] = ConstraintEvidence(priority.id, f"{high} ≻ {low}", expression.sexpr())
        if logical:
            solver = self.solver()
            result, core = _core(self.budget, solver, logical)
            if result != z3.sat:
                affected = set(incoming) | {high for edges in incoming.values() for high, _ in edges}
                disabled.update(affected)
                if result == z3.unsat and core:
                    proof = Evidence("UNSAT", tuple(raw[identifier] for identifier in core), unsat_core=core)
                    self.result.verdicts.append(Verdict("priority_conflict", core, proof))
                else:
                    self._inconclusive([item[0] for item in logical], self.budget.reason(solver))
        usable = {identifier for identifier in incoming if identifier not in disabled}
        while usable:
            ready = sorted(identifier for identifier in usable if all(high not in usable for high, _ in incoming[identifier]))
            if not ready:  # Strict precedence has already been checked by Z3.
                disabled.update(usable)
                break
            for identifier in ready:
                rule = rules[identifier]
                guards = [rule.guard] if rule.guard else []
                evidence = set(rule.evidence)
                for high, edge in incoming[identifier]:
                    if high in disabled:
                        disabled.add(identifier)
                        break
                    higher = rules[high]
                    evidence.update((high, edge, *higher.evidence))
                    if higher.guard is None:
                        fact = Expr("boolean", higher.statement.source, value=False)
                        guards.append(fact)
                    else:
                        guards.append(negate(higher.guard))
                else:
                    combined = combine("and", rule.statement.source, *guards)
                    rules[identifier] = replace(rule, guard=combined, evidence=tuple(sorted(evidence)))
                usable.remove(identifier)
        for identifier in sorted(disabled):
            by_id[identifier].reason = "unresolved_priority"
            rules.pop(identifier, None)

    def _resolve(self):
        items = self.result.scope.interpretations
        # Ambiguous premises are not used to disambiguate other instructions.
        premises = [self._formula(item.options[0]) for item in items if len(item.options) == 1
                    and item.options[0].statement.kind in {"assumption", "definition"}]
        for item in items:
            rule = self._resolve_ambiguity(item, premises)
            if rule:
                self.result.rules[rule.id] = rule
        self.unresolved_premises = tuple(item.entry.id for item in items if item.reason
                                         and _PREMISE.match(item.entry.clause.visible))
        self._resolve_priorities()

    def _reachable(self, rules, facts, premise_solver):
        for rule in rules:
            if rule.guard is None or not self.budget.left():
                continue
            guard = self.compiled.expression(rule.guard)
            result = self.budget.check(premise_solver, guard)
            if result == z3.unsat and not rule.evidence:
                proof_solver = self.solver(*self.domains)
                result, core = _core(self.budget, proof_solver, [(item.id, self._formula(item)) for item in facts], (guard,))
                if result == z3.unsat:
                    ids, proof = self._material((*core, rule.id), assumptions=(f"guard: {guard.sexpr()}",),
                                                core=(*core, rule.id))
                    self.result.verdicts.append(Verdict("unreachable_condition", ids, proof))
            elif result == z3.unknown:
                self._inconclusive([rule.id], self.budget.reason(premise_solver))

    def _check_completeness(self, premise_solver, facts):
        rules = self.result.rules
        named = {rule.statement.name: rule for rule in rules.values()
                 if rule.statement.kind == "rule" and rule.statement.name}
        for item in self.result.scope.interpretations:
            declaration = rules.get(item.entry.id)
            if declaration is None or declaration.statement.kind != "completeness":
                continue
            refs = declaration.statement.names
            if any(name not in named for name in refs):
                item.reason = "undefined_rule"
                rules.pop(declaration.id)
                continue
            if any(named[name].guard is None for name in refs):
                continue
            guards = [named[name].guard for name in refs]
            names = set().union(*(references(guard) for guard in guards))
            if any(self.result.scope.symbols[name].role != "context" for name in names):
                item.reason = "context_dependency"
                rules.pop(declaration.id)
                continue
            gap = z3.Not(z3.Or(*(self.compiled.expression(guard) for guard in guards)))
            status = self.budget.check(premise_solver, gap)
            premises = _linked_facts(names, facts)
            ids = tuple(sorted({declaration.id, *(named[name].id for name in refs),
                                *(identifier for name in refs for identifier in named[name].evidence),
                                *(fact.id for fact in premises)}))
            if status == z3.sat:
                lines = tuple(ConstraintEvidence(named[name].id, mathematical(named[name].guard),
                                                 self.compiled.expression(named[name].guard).sexpr()) for name in refs)
                used = names.union(*(references(fact.formula) for fact in premises))
                model = self.compiled.values(premise_solver.model(), used)
                assumptions = (gap.sexpr(), *(self._formula(fact).sexpr() for fact in premises))
                proof = Evidence("SAT", lines, assumptions, model)
                self.result.verdicts.append(Verdict("coverage_gap", ids, proof))
            elif status == z3.unknown:
                self._inconclusive(ids, self.budget.reason(premise_solver))

    def _component(self, rules, facts, premise_solver):
        fact_terms = [(rule.id, self._formula(rule)) for rule in facts]
        terms = [(rule.id, self._formula(rule)) for rule in rules]
        rule_ids = [rule.id for rule in rules]
        global_solver = self.solver(*self.domains, *(term for _, term in fact_terms + terms))
        result = self.budget.check(global_solver)
        if result == z3.unknown:
            self._inconclusive(rule_ids, self.budget.reason(global_solver))
            return
        if result == z3.unsat:
            proof_solver = self.solver(*self.domains)
            status, core = _core(self.budget, proof_solver, fact_terms + terms)
            if status == z3.unsat and core:
                ids, proof = self._material(core)
                self.result.verdicts.append(Verdict("contradiction", ids, proof))
            else:
                self._inconclusive(rule_ids, self.budget.reason(proof_solver))
            return
        names = self.compiled.connected_names(set().union(*(references(rule.formula) for rule in rules)))
        symbols = self.result.scope.symbols
        decision_names = sorted(name for name in names if symbols[name].role == "decision")
        context_names = sorted(names - set(decision_names))
        self.result.checks.append(Evidence("SAT", decision_model=self.compiled.values(global_solver.model(), decision_names),
                                           context_witness=self.compiled.values(global_solver.model(), context_names)))
        if context_names and self.unresolved_premises:
            self._inconclusive([*rule_ids, *self.unresolved_premises], "unresolved_premises")
        elif context_names:
            decision_domain = self.compiled.domain_constraints(decision_names)
            formula = self.compiled.conjunction([*decision_domain, *(term for _, term in terms)])
            projected = project_exists(self.budget, formula, [self.compiled.variables[name] for name in decision_names])
            if projected is None:
                reason = "timeout" if not self.budget.left() else "projection_inconclusive"
                self._inconclusive(rule_ids, reason)
                return
            status = self.budget.check(premise_solver, z3.Not(projected))
            if status == z3.unknown:
                self._inconclusive(rule_ids, self.budget.reason(premise_solver))
            if status == z3.sat:
                linked_facts = _linked_facts(set(context_names), facts)
                linked_names = set(context_names).union(*(references(fact.formula) for fact in linked_facts))
                witness = self._witness(premise_solver, projected, linked_names)
                fixed = tuple(self.compiled.variables[name] == self.compiled.literal(value, name)
                              for name, value in witness.items())
                proof_solver = self.solver(*self.domains)
                status, core = _core(self.budget, proof_solver, fact_terms + terms, fixed)
                if status == z3.unsat and core:
                    # Keep explicit premises even when the grounded core can be checked without them.
                    used = {name for identifier in core for name in references(self.result.rules[identifier].formula)}
                    core_facts = _linked_facts(used, linked_facts)
                    fact_ids = [fact.id for fact in core_facts]
                    used.update(set().union(*(references(fact.formula) for fact in core_facts)))
                    relevant = {name: value for name, value in witness.items() if name in used}
                    ids, proof = self._material(tuple(dict.fromkeys((*core, *fact_ids))), relevant, core=core)
                    self.result.verdicts.append(Verdict("conditional_conflict", ids, proof))
                else:
                    self._inconclusive(rule_ids, self.budget.reason(proof_solver))
                return
        if len(terms) <= 16:
            redundant = self.solver(*self.domains, *(term for _, term in fact_terms))
            for index, (identifier, term) in enumerate(terms):
                if len(terms) < 2 or not self.budget.left():
                    break
                other = terms[:index] + terms[index + 1:]
                if self.budget.check(redundant, *(item[1] for item in other), z3.Not(term)) == z3.unsat:
                    self.result.observations.append((identifier, *(item[0] for item in other)))

    def _witness(self, premise_solver, projection, names):
        model = premise_solver.model()
        count_names = sorted(name for name in names if self.result.scope.symbols[name].domain == "nonnegative")
        if not count_names or self.budget.left() < 25:
            return self.compiled.values(model, names)
        optimize = z3.Optimize(ctx=self.ctx)
        optimize.set(timeout=min(100, self.budget.left()))
        optimize.add(*premise_solver.assertions(), z3.Not(projection))
        for name in count_names:
            optimize.minimize(self.compiled.variables[name])
        if optimize.check() == z3.sat:
            model = optimize.model()
        return self.compiled.values(model, names)

    def run(self):
        self._resolve()
        typed = list(self.result.rules.values())
        facts = [rule for rule in typed if rule.statement.kind in {"assumption", "definition"}]
        base = [self._formula(rule) for rule in facts]
        premise_solver = self.solver(*self.domains, *base)
        result = self.budget.check(premise_solver)
        if result == z3.unsat:
            solver = self.solver(*self.domains)
            status, core = _core(self.budget, solver, [(rule.id, self._formula(rule)) for rule in facts])
            if status == z3.unsat and core:
                ids, proof = self._material(core)
                self.result.verdicts.append(Verdict("impossible_context", ids, proof))
            else:
                self._inconclusive([fact.id for fact in facts], self.budget.reason(solver))
            return self.result
        rules = [rule for rule in typed if rule.statement.kind == "rule" and rule.statement.modality == "MUST"]
        if result == z3.unknown:
            self._inconclusive([rule.id for rule in rules + facts], self.budget.reason(premise_solver))
            return self.result
        components = _components(rules, self.compiled.connected_names)
        for component in components:
            self._component(component, facts, premise_solver)
        if len(components) > 1 and not any(item.code == "contradiction" for item in self.result.verdicts):
            self._check_global(rules, facts)
        if not self.unresolved_premises:
            self._reachable(rules, facts, premise_solver)
            self._check_completeness(premise_solver, facts)
        return self.result

    def _check_global(self, rules, facts):
        terms = [(rule.id, self._formula(rule)) for rule in facts + rules]
        solver = self.solver(*self.domains, *(expression for _, expression in terms))
        result = self.budget.check(solver)
        if result == z3.unsat:
            core_solver = self.solver(*self.domains)
            status, core = _core(self.budget, core_solver, terms)
            if status == z3.unsat and core:
                ids, proof = self._material(core)
                self.result.checks.clear()
                self.result.verdicts.append(Verdict("contradiction", ids, proof))
                return
            result = z3.unknown
        if result == z3.unknown:
            self._inconclusive([rule.id for rule in rules], self.budget.reason(solver))


def _components(rules, connected_names):
    groups = []
    for rule in rules:
        names = connected_names(references(rule.formula))
        compatible = []
        disjoint = []
        for shared, group in groups:
            (compatible if names & shared else disjoint).append((shared, group))
        all_names = names.union(*(shared for shared, _ in compatible))
        merged = [item for _, group in compatible for item in group] + [rule]
        groups = [*disjoint, (all_names, merged)]
    return sorted((sorted(group, key=lambda rule: rule.id) for _, group in groups), key=lambda group: group[0].id)


def _linked_facts(names, facts):
    shared = set(names)
    linked = []
    pending = list(facts)
    while pending:
        found = [fact for fact in pending if references(fact.formula) & shared]
        if not found:
            break
        shared.update(set().union(*(references(fact.formula) for fact in found)))
        linked.extend(found)
        pending = [fact for fact in pending if fact not in found]
    return linked


def verify(scopes: list[Scope], timeout_ms: int = SOLVER_TIMEOUT_MS, on_compiled=None) -> list[CheckedScope]:
    budget = Budget(timeout_ms)
    compiled = [_Reasoner(scope, budget) for scope in scopes if scope.symbols or any(
        item.options for item in scope.interpretations
    )]
    if on_compiled:
        on_compiled()
    return [item.run() for item in compiled]

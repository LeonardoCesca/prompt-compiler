from dataclasses import dataclass
from re import fullmatch

import z3

from .constraints import Constraints
from .reasoning import Budget, _core, mathematical
from .reporting import Report
from .semantics import Scope


@dataclass(frozen=True)
class Activation:
    instruction_id: str
    state: str
    modality: str
    expression: str


@dataclass(frozen=True)
class Scenario:
    status: str
    activations: tuple[Activation, ...] = ()
    model: dict[str, bool | int | str] | None = None
    core: tuple[str, ...] = ()


def inspect_scenario(report: Report, scope_name: str, assignments: dict[str, bool | int | str]) -> Scenario:
    scope = next(item for item in report.scopes if item.name == scope_name)
    symbols = {symbol.name: symbol for symbol in scope.symbols}
    compiled = Constraints(Scope(scope_name, symbols, []))
    budget = Budget(750)
    fixed = []
    for name, value in sorted(assignments.items()):
        if name not in symbols or symbols[name].role != "context":
            raise ValueError("Unknown context symbol.")
        sort = symbols[name].sort
        if sort == "boolean" and type(value) is not bool or sort == "integer" and type(value) is not int:
            raise ValueError("The value does not match the symbol type.")
        if sort == "real" and not fullmatch(r"-?[0-9]{1,12}(?:[./][0-9]{1,10})?", str(value)):
            raise ValueError("Enter an integer, a decimal, or an exact rational.")
        if sort == "real" and "/" in str(value) and not int(str(value).split("/")[1]):
            raise ValueError("The denominator must be positive.")
        fixed.append(compiled.variables[name] == compiled.literal(value, name))
    rules = [item.semantic for item in report.instructions if item.scope == scope_name and item.semantic]
    premises = [rule for rule in rules if rule.statement.kind in {"assumption", "definition"}]
    obligations = [rule for rule in rules if rule.statement.kind == "rule"]
    base = [*compiled.domain_constraints(), *fixed]
    solver = budget.solver(compiled.ctx)
    solver.add(*base, *(compiled.expression(rule.formula) for rule in premises))
    status = budget.check(solver)
    if status == z3.unknown:
        return Scenario("UNKNOWN")
    if status == z3.unsat:
        tracked = budget.solver(compiled.ctx)
        tracked.add(*base)
        _, core = _core(budget, tracked, [(rule.id, compiled.expression(rule.formula)) for rule in premises])
        return Scenario("IMPOSSIBLE_CONTEXT", core=core)
    states = []
    for rule in obligations:
        activation = "ACTIVE"
        if rule.guard:
            guard = compiled.expression(rule.guard)
            possible = budget.check(solver, guard)
            alternative = budget.check(solver, z3.Not(guard))
            if z3.unknown in (possible, alternative):
                activation = "UNKNOWN"
            elif possible == z3.unsat:
                activation = "INACTIVE"
            elif alternative == z3.sat:
                activation = "CONTINGENT"
        states.append(Activation(rule.id, activation, rule.statement.modality, mathematical(rule.constraint)))
    mandatory = [rule for rule in obligations if rule.statement.modality == "MUST"]
    tracked = budget.solver(compiled.ctx)
    tracked.add(*base)
    status, core = _core(budget, tracked, [(rule.id, compiled.expression(rule.formula)) for rule in premises + mandatory])
    if status == z3.sat:
        names = {name for name, symbol in symbols.items() if symbol.role == "decision"}
        model = compiled.values(tracked.model(), names)
        return Scenario("SAT", tuple(states), model)
    return Scenario("UNSAT" if status == z3.unsat else "UNKNOWN", tuple(states), core=core)

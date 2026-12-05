from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import product

from benchmarks.generated.scenarios import truth
from prompt_compiler.models import Status


@dataclass(frozen=True)
class Variable:
    name: str
    sort: str
    domain: tuple


@dataclass(frozen=True)
class Obligation:
    consequent: str | tuple
    guards: tuple = ()
    exception: str | tuple | None = None

    def holds(self, values):
        return (not all(truth(guard, values) for guard in self.guards)
                or (self.exception is not None and truth(self.exception, values))
                or truth(self.consequent, values))


@dataclass(frozen=True)
class Problem:
    family: str
    context: tuple[Variable, ...]
    decisions: tuple[Variable, ...]
    rules: tuple[Obligation, ...]
    assumptions: tuple = ()


def assignments(variables):
    names = [variable.name for variable in variables]
    return tuple(dict(zip(names, values, strict=True)) for values in product(*(variable.domain for variable in variables)))


def truth_table(problem: Problem):
    possible_outputs = assignments(problem.decisions)
    return tuple(
        (context, tuple(all(rule.holds(context | decision) for rule in problem.rules) for decision in possible_outputs))
        for context in assignments(problem.context) if all(truth(test, context) for test in problem.assumptions)
    )


def _value(value, language):
    if isinstance(value, bool):
        return ("verdadeiro" if value else "falso") if language == "pt" else str(value).lower()
    if isinstance(value, Fraction):
        decimal = format(Decimal(value.numerator) / Decimal(value.denominator), "f")
        return decimal.replace(".", ",") if language == "pt" else decimal
    return str(value)


def _expr(expression, language):
    if not isinstance(expression, tuple):
        return _value(expression, language)
    op, *args = expression
    symbols = {"ge": ">=", "le": "<=", "gt": ">", "lt": "<", "eq": "=", "ne": "!="}
    if op in symbols:
        return f"{_expr(args[0], language)} {symbols[op]} {_expr(args[1], language)}"
    if op == "not":
        word = "não" if language == "pt" else "not"
        return f"{word} ({_expr(args[0], language)})"
    operators = {
        "en": {"and": "and", "or": "or", "implies": "implies", "iff": "if and only if"},
        "pt": {"and": "e", "or": "ou", "implies": "implica", "iff": "se e somente se"},
    }
    return "(" + f" {operators[language][op]} ".join(_expr(arg, language) for arg in args) + ")"


def _limit(variable):
    if variable.sort == "integer":
        return ("and", ("ge", variable.name, min(variable.domain)), ("le", variable.name, max(variable.domain)))
    return ("or", *(("eq", variable.name, value) for value in variable.domain))


def _cardinality(effect):
    if not isinstance(effect, tuple) or effect[0] not in {"ge", "le", "eq"}:
        return None
    op, lhs, rhs = effect
    if isinstance(lhs, tuple) and lhs[0] == "sum":
        return op, lhs[1][1:], rhs
    return None


def render_problem(problem: Problem, language: str, *, reorder=False, indented=False):
    en = language == "en"
    sorts = {"boolean": "booleano", "integer": "inteiro", "real": "real"}
    lines = []
    for role, variables in (("context", problem.context), ("decision", problem.decisions)):
        for variable in variables:
            if en:
                lines.append(f"{role.title()} {variable.name} is {variable.sort}.")
            else:
                role_word = "Contexto" if role == "context" else "Decisão"
                lines.append(f"{role_word} {variable.name} é {sorts[variable.sort]}.")
            if variable.sort != "boolean":
                directive = {"context": "Assume", "decision": "Require"}[role] if en else (
                    "Suponha" if role == "context" else "Exija"
                )
                lines.append(f"{directive} {_expr(_limit(variable), language)}.")
    for assumption in problem.assumptions:
        lines.append(f"{'Assume' if en else 'Suponha'} {_expr(assumption, language)}.")
    for rule in reversed(problem.rules) if reorder else problem.rules:
        if cardinality := _cardinality(rule.consequent):
            op, names, count = cardinality
            quantifiers = ({"ge": "at least", "le": "at most", "eq": "exactly"} if en else
                           {"ge": "pelo menos", "le": "no máximo", "eq": "exatamente"})
            effect = f"execute {quantifiers[op]} {count} {'of' if en else 'de'} [{','.join(names)}]"
        else:
            effect = f"{'require' if en else 'exija'} {_expr(rule.consequent, language)}"
        for guard in reversed(rule.guards):
            effect = f"{'if' if en else 'se'} {_expr(guard, language)}, {effect}"
        if rule.exception is not None:
            effect += f", {'except when' if en else 'exceto quando'} {_expr(rule.exception, language)}"
        lines.append(effect[0].upper() + effect[1:] + ".")
    return "\n".join(f"   {index}.  {line}" if indented else line for index, line in enumerate(lines, 1))


def ir_tree(expression):
    if expression.op == "ref":
        return expression.value
    if expression.op == "number":
        return Fraction(str(expression.value))
    if expression.op in {"boolean", "enum"}:
        return expression.value
    return (expression.op, *(ir_tree(child) for child in expression.children))


def interpreted_table(report, problem: Problem):
    """Evaluate the emitted IR with Python, independently of Z3 and the source model."""
    if report.unknown_instructions:
        return None
    semantics = [entry.semantic for entry in report.instructions]
    facts = [ir_tree(rule.formula) for rule in semantics if rule.statement.kind in {"definition", "assumption"}]
    obligations = [ir_tree(rule.formula) for rule in semantics
                   if rule.statement.kind == "rule" and rule.statement.modality == "MUST"]
    outputs = assignments(problem.decisions)
    expected_sorts = {v.name: ("context", v.sort) for v in problem.context}
    expected_sorts.update({v.name: ("decision", v.sort) for v in problem.decisions})
    actual = {symbol.name: (symbol.role, symbol.sort) for scope in report.scopes for symbol in scope.symbols}
    if actual != expected_sorts:
        return None
    return tuple(
        (context, tuple(all(truth(rule, context | output) for rule in obligations) for output in outputs))
        for context in assignments(problem.context) if all(truth(fact, context) for fact in facts)
    )


def outcome(table):
    if not table:
        return "IMPOSSIBLE_CONTEXT"
    failing = sum(not any(row) for _, row in table)
    if failing == len(table):
        return "CONTRADICTION"
    return "CONDITIONAL_CONFLICT" if failing else "COMPATIBLE"


def observed_outcome(report):
    proved = {item.category for item in report.findings if item.classification is Status.PROVEN}
    if report.unknown_instructions or report.summary.verification_status in {"PARTIAL", "UNKNOWN"}:
        return "ABSTAINED"
    return next((category for category in ("IMPOSSIBLE_CONTEXT", "CONTRADICTION", "CONDITIONAL_CONFLICT")
                 if category in proved), "COMPATIBLE")


def valid_witnesses(report, table):
    restricted = [(values, not any(row)) for values, row in table]
    checks = []
    for item in report.findings:
        if item.classification is not Status.PROVEN or item.category != "CONDITIONAL_CONFLICT":
            continue
        witness = {name: Fraction(value) if isinstance(value, str) else value
                   for name, value in (item.verification.context_witness or {}).items()}
        extensions = [blocked for values, blocked in restricted
                      if all(name in values and values[name] == value for name, value in witness.items())]
        checks.append(bool(witness and extensions and all(extensions)))
    return tuple(checks)

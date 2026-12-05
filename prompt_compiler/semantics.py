from dataclasses import dataclass

from .source import Clause
from .syntax import Expr, Parsed, Statement, combine, negate, references

FORMATS = ("json", "csv", "xml", "markdown", "plain_text")
_COUNTS = {"input.words", *(f"output.{unit}" for unit in
                           ("words", "characters", "sentences", "paragraphs", "bullet_points"))}
_BUILTINS = {
    **{name: "integer" for name in _COUNTS},
    "output.format": "enum",
    "output.citations": "boolean",
    "output.links": "boolean",
    "output.examples": "boolean",
    "output.report_errors": "boolean",
    "context.error": "boolean",
    "context.evidence": "boolean",
    "context.severity": "real",
    **{f"property.{entity}.{adjective}": "boolean" for entity in ("report", "problem")
       for adjective in ("critical", "public", "relevant")},
}
_NUMERIC = {"integer", "real", "number"}


@dataclass(frozen=True)
class Symbol:
    name: str
    role: str
    sort: str
    domain: str | None = None
    declared_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    id: str
    clause: Clause
    parsed: Parsed


@dataclass(frozen=True)
class Rule:
    id: str
    statement: Statement
    guard: Expr | None
    constraint: Expr | None
    evidence: tuple[str, ...] = ()

    @property
    def formula(self) -> Expr | None:
        if self.guard is None or self.constraint is None:
            return self.constraint
        return combine("implies", self.statement.source, self.guard, self.constraint)


@dataclass
class Interpretation:
    entry: Entry
    options: tuple[Rule, ...] = ()
    reason: str | None = None


@dataclass
class Scope:
    name: str
    symbols: dict[str, Symbol]
    interpretations: list[Interpretation]


def _expressions(statement: Statement):
    return tuple(expr for expr in (statement.expression, statement.guard, statement.exception, statement.necessary) if expr)


def _symbol_table(entries: list[Entry]) -> tuple[dict[str, Symbol], set[str]]:
    declarations: dict[str, list[tuple[Statement, str]]] = {}
    defined = set()
    used = set()
    decisions = set()
    for entry in entries:
        for statement in entry.parsed.alternatives:
            if statement.kind == "declaration":
                declarations.setdefault(statement.name, []).append((statement, entry.id))
            if statement.kind == "definition":
                defined.add(statement.name)
            for expression in _expressions(statement):
                used.update(references(expression))
            if statement.kind == "rule" and statement.expression:
                decisions.update(references(statement.expression))
    table = {}
    incompatible = set()
    for name in sorted(used | defined | declarations.keys()):
        if name in declarations:
            stated = {(declaration.role, declaration.sort) for declaration, _ in declarations[name]}
            if len(stated) != 1:
                incompatible.add(name)
                continue
            role, sort = next(iter(stated))
            if name in defined and (role, sort) != ("context", "boolean"):
                incompatible.add(name)
                continue
            origin = tuple(identifier for _, identifier in declarations[name])
        elif name in _BUILTINS:
            sort = _BUILTINS[name]
            role = "decision" if name.startswith("output.") else "context"
            origin = ()
        elif name.startswith(("cardinality.total.", "cardinality.distinct.")):
            sort, role, origin = "integer", "decision", ()
        elif name in defined or len(name) == 1 or "_" in name:
            sort = "boolean"
            role = "decision" if name in decisions and name not in defined else "context"
            origin = ()
        else:
            continue
        counted = name in _COUNTS or name.startswith("cardinality.")
        domain = "nonnegative" if counted else "output_format" if sort == "enum" else None
        table[name] = Symbol(name, role, sort, domain, origin)
    return table, incompatible


def _sort(expression: Expr, symbols: dict[str, Symbol]) -> str:
    op = expression.op
    if op == "ref":
        return symbols[str(expression.value)].sort
    if op in {"number", "enum"}:
        return op
    if op == "boolean":
        return "boolean"
    sorts = [_sort(child, symbols) for child in expression.children]
    if op == "finite_set" and all(sort == "boolean" for sort in sorts):
        return "finite_set"
    if op == "sum" and sorts == ["finite_set"]:
        return "integer"
    if op in {"and", "or", "not", "implies", "iff"} and all(sort == "boolean" for sort in sorts):
        return "boolean"
    if op in {"eq", "ne", "ge", "gt", "le", "lt"}:
        lhs, rhs = sorts
        if lhs in _NUMERIC and rhs in _NUMERIC:
            return "boolean"
        if lhs == rhs == "enum" and op in {"eq", "ne"}:
            return "boolean"
    return "incompatible"


def effective_guard(statement: Statement) -> Expr | None:
    if statement.exception is None:
        return statement.guard
    exception = negate(statement.exception)
    if statement.guard is None:
        return exception
    return combine("and", statement.source, statement.guard, exception)


def _interpret(entry: Entry, symbols: dict[str, Symbol], incompatible: set[str]) -> Interpretation:
    if entry.parsed.reason:
        return Interpretation(entry, reason=entry.parsed.reason)
    options = []
    for statement in entry.parsed.alternatives:
        expressions = _expressions(statement)
        used = set().union(*(references(item) for item in expressions))
        declared = {statement.name} if statement.kind == "declaration" else set()
        if used & incompatible or declared & incompatible:
            return Interpretation(entry, reason="incompatible_declaration")
        if used - symbols.keys():
            return Interpretation(entry, reason="undefined_symbol")
        if any(_sort(item, symbols) != "boolean" for item in expressions):
            return Interpretation(entry, reason="incompatible_type")
        effect = statement.expression
        if statement.necessary:
            effect = combine("implies", statement.source, effect, statement.necessary)
        if statement.kind in {"definition", "assumption"}:
            if any(symbols[name].role != "context" for name in used):
                return Interpretation(entry, reason="context_dependency")
            if statement.kind == "definition":
                if statement.name not in symbols or symbols[statement.name].role != "context":
                    return Interpretation(entry, reason="incompatible_declaration")
                ref = Expr("ref", statement.source, value=statement.name)
                effect = combine("iff", statement.source, ref, effect)
        options.append(Rule(entry.id, statement, effective_guard(statement), effect))
    return Interpretation(entry, tuple(options))


def resolve(entries: list[Entry]) -> list[Scope]:
    groups: dict[str, list[Entry]] = {}
    for entry in entries:
        groups.setdefault(entry.clause.scope or "unresolved", []).append(entry)
    scopes = []
    for name, group in groups.items():
        symbols, incompatible = _symbol_table(group)
        interpretations = [_interpret(entry, symbols, incompatible) for entry in group]
        scopes.append(Scope(name, symbols, interpretations))
    return scopes

import json
import re
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path

from lark import Lark, Token, Tree, UnexpectedInput

from .models import Span
from .source import Clause, Normalized, normalize_clause

GRAMMAR_VERSION = "1.1.0"
_DIR = Path(__file__).with_name("grammars")
_COMPOSITION = (_DIR / "composition.lark").read_text(encoding="utf-8")
_CARDINALS = json.loads((_DIR / "cardinals.json").read_text(encoding="utf-8"))


def _grammar(language: str) -> str:
    words = "|".join(re.escape(word) for word in _CARDINALS[language])
    return "\n".join((
        _COMPOSITION, (_DIR / f"{language}.lark").read_text(encoding="utf-8"),
        rf"COUNT_LITERAL: /(?:{words})\b/",
    ))


_PARSERS = {
    language: Lark(_grammar(language), parser="lalr", propagate_positions=True)
    for language in ("en", "pt")
}
_COMPARE = {"ge", "le", "gt", "lt", "ne", "eq"}
_COORDINATION = {"and": "and", "e": "and", "or": "or", "ou": "or"}


@dataclass(frozen=True)
class Expr:
    op: str
    source: Span
    children: tuple["Expr", ...] = ()
    value: str | int | bool | None = None

    def structure(self) -> tuple:
        return self.op, self.value, tuple(child.structure() for child in self.children)


@dataclass(frozen=True)
class Statement:
    kind: str
    source: Span
    scope: str
    expression: Expr | None = None
    guard: Expr | None = None
    exception: Expr | None = None
    modality: str = "MUST"
    name: str | None = None
    target: str | None = None
    sort: str | None = None
    role: str | None = None
    names: tuple[str, ...] = ()
    necessary: Expr | None = None

    def semantics(self) -> tuple:
        expressions = (self.expression, self.guard, self.exception, self.necessary)
        return (
            self.kind, self.scope, self.modality, self.name, self.target, self.sort, self.role, self.names,
            *(expression.structure() if expression else None for expression in expressions),
        )


@dataclass(frozen=True)
class Parsed:
    alternatives: tuple[Statement, ...] = ()
    reason: str | None = None


class SyntaxBudget(Exception):
    """A clause exceeds the bounded grammar workload."""


def _check_budget(root: Tree):
    stack = [(root, 0)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > 500 or depth > 24:
            raise SyntaxBudget
        stack.extend((child, depth + 1) for child in node.children if isinstance(child, Tree))


def negate(expression: Expr) -> Expr:
    return Expr("not", expression.source, (expression,))


def combine(op: str, source: Span, *children: Expr) -> Expr:
    return Expr(op, source, children)


def references(expression: Expr) -> set[str]:
    if expression.op == "ref":
        return {str(expression.value)}
    return {name for child in expression.children for name in references(child)}


def _groupings(parts: list[Expr], operators: list[str], span: Span) -> tuple[Expr, ...]:
    if not operators:
        return (parts[0],)
    if len(set(operators)) == 1:
        return (combine(operators[0], span, *parts),)
    if len(operators) > 4:
        raise SyntaxBudget
    choices = {}
    for index, operator in enumerate(operators):
        left = _groupings(parts[:index + 1], operators[:index], span)
        right = _groupings(parts[index + 1:], operators[index + 1:], span)
        for lhs, rhs in product(left, right):
            expression = combine(operator, span, lhs, rhs)
            choices.setdefault(expression.structure(), expression)
    return tuple(choices.values())


class _Builder:
    def __init__(self, clause: Clause, normalized: Normalized, numbers: dict[str, int]):
        self.source = clause.source
        self.scope = clause.scope
        self.normalized = normalized
        self.numbers = numbers

    def span(self, node: Tree | Token) -> Span:
        meta = node.meta if isinstance(node, Tree) else node
        return self.normalized.span(self.source, meta.start_pos, meta.end_pos)

    def expression(self, node: Tree) -> Expr:
        kind = str(node.data)
        parts = list(node.children)
        span = self.span(node)
        if kind == "atom":
            return Expr("ref", span, value=str(parts[0]))
        if kind in {"true", "false"}:
            return Expr("boolean", span, value=kind == "true")
        if kind == "coordination":
            operands = [self.expression(child) for child in parts[::2]]
            ops = [_COORDINATION[str(child)] for child in parts[1::2]]
            choices = _groupings(operands, ops, span)
            return choices[0] if len(choices) == 1 else combine("alternatives", span, *choices)
        if kind in {"grouped", "action", "assertion", "property"}:
            return self.expression(parts[0])
        if kind in {"report_property", "problem_property"}:
            entity = kind.split("_")[0]
            return Expr("ref", span, value=f"property.{entity}.{parts[0].data}")
        if kind in {"negate", "prohibition"}:
            return combine("not", span, self.expression(parts[0]))
        if kind in {"implies", "iff"}:
            return combine(kind, span, *(self.expression(part) for part in parts))
        if kind in {"error", "critical", "public", "relevant"}:
            symbol = "context.error" if kind == "error" else f"property.{kind}"
            return Expr("ref", span, value=symbol)
        if kind in {"comparison", "severity_comparison"}:
            name = "context.severity" if kind == "severity_comparison" else str(parts.pop(0))
            operator, number = parts
            ref_span = span if kind == "severity_comparison" else span.slice(0, len(name))
            ref = Expr("ref", ref_span, value=name)
            literal = Expr("number", self.span(number), value=str(number).replace(",", "."))
            return combine(str(operator.data), span, ref, literal)
        if kind in {"count", "input_count"}:
            attribute = f"output.{parts[1].data}" if kind == "count" else "input.words"
            return self.bound(parts[0], Expr("ref", span, value=attribute))
        if kind == "nominal_count":
            subject, *measures = parts
            # Keep entity and noun identity lexical. The grammar supplies the relation,
            # without interpreting the name of the entity or its members.
            entity = str(subject).strip().split(" ", 1)[1].replace(" ", "_")
            clauses = []
            for measurement in measures:
                bound, member = measurement.children
                noun = member.children[0]
                kind_of_count = "distinct" if member.data == "distinct_member" else "total"
                name = str(noun.data) if isinstance(noun, Tree) else str(noun)
                reference = Expr("ref", self.span(noun), value=f"cardinality.{kind_of_count}.{entity}.{name}")
                clauses.append(self.bound(bound, reference))
            return clauses[0] if len(clauses) == 1 else combine("and", span, *clauses)
        if kind == "format":
            choice = Expr("enum", self.span(parts[0]), value=str(parts[0].data))
            return combine("eq", span, Expr("ref", span, value="output.format"), choice)
        if kind in {"inclusion", "omission"}:
            feature = Expr("ref", self.span(parts[0]), value=f"output.{parts[0].data}")
            return feature if kind == "inclusion" else negate(feature)
        if kind == "cardinality":
            quantifier, items = parts
            refs = self.symbols(items)
            op = str(quantifier.data)
            if len({item.value for item in refs}) != len(refs):
                raise SyntaxBudget
            members = Expr("finite_set", self.span(items), refs)
            total = Expr("sum", self.span(items), (members,))
            if op == "all":
                return combine("and", span, *refs)
            if op == "none":
                return combine("not", span, combine("or", span, *refs))
            if op == "some":
                return combine("or", span, *refs)
            bound = Expr("number", self.span(quantifier), value=str(quantifier.children[0]))
            return combine(op, span, total, bound)
        if kind == "error_policy":
            action = Expr("ref", span, value="output.report_errors")
            evidence = Expr("ref", span, value="context.evidence")
            return combine("implies", span, action, evidence)
        raise AssertionError(f"Grammar expression {kind} has no AST mapping")

    def symbols(self, items: Tree) -> tuple[Expr, ...]:
        return tuple(Expr("ref", self.span(token), value=str(token)) for token in items.children)

    def bound(self, node: Tree, attribute: Expr) -> Expr:
        span = self.span(node)
        numbers = tuple(
            Expr("number", self.span(token), value=str(self.numbers.get(str(token), str(token))))
            for token in node.children if token.type in {"INT", "COUNT_LITERAL"}
        )
        if node.data == "between":
            return combine("and", span, combine("ge", span, attribute, numbers[0]),
                           combine("le", span, attribute, numbers[1]))
        return combine(str(node.data), span, attribute, numbers[0])

    def statement(self, node: Tree) -> Statement:
        kind = str(node.data)
        parts = list(node.children)
        span = self.span(node)
        if kind == "labeled":
            return replace(self.statement(parts[1]), name=str(parts[0]), source=span)
        if kind in {"conditional", "unless"}:
            guard = self.expression(parts[0])
            if kind == "unless":
                guard = negate(guard)
            child = self.statement(parts[1])
            if child.guard:
                guard = combine("and", span, guard, child.guard)
            return replace(child, guard=guard, source=span)
        if kind == "requirement":
            modality = "MUST"
            if parts[0].data in {"must", "may", "should"}:
                modality = str(parts.pop(0).data).upper()
            effect = self.expression(parts.pop(0))
            exception = None
            necessary = None
            for child in parts:
                qualifier = self.expression(child.children[0])
                if child.data == "exception":
                    exception = qualifier
                else:
                    necessary = qualifier
            return Statement("rule", span, self.scope, expression=effect, modality=modality,
                             exception=exception, necessary=necessary)
        if kind == "declaration":
            return Statement(kind, span, self.scope, name=str(parts[1]),
                             role=str(parts[0].data).split("_")[0], sort=str(parts[2].data).split("_")[0])
        if kind in {"definition", "property_definition"}:
            name = f"property.problem.{parts[0].data}" if kind == "property_definition" else str(parts[0])
            return Statement("definition", span, self.scope, self.expression(parts[1]), name=name)
        if kind == "assumption":
            return Statement(kind, span, self.scope, self.expression(parts[0]))
        if kind == "priority":
            return Statement(kind, span, self.scope, name=str(parts[0]), target=str(parts[1]))
        if kind == "completeness":
            return Statement(kind, span, self.scope, names=tuple(str(item.value) for item in self.symbols(parts[0])))
        raise AssertionError(f"Grammar statement {kind} has no AST mapping")


def _expand(expr: Expr | None) -> tuple[Expr | None, ...]:
    if expr is None:
        return (None,)
    if expr.op == "alternatives":
        return tuple(option for child in expr.children for option in _expand(child))
    children = tuple(_expand(child) for child in expr.children)
    size = 1
    for choices in children:
        size *= len(choices)
    if size > 16:
        raise SyntaxBudget
    return tuple(replace(expr, children=choices) for choices in product(*children))


def parse_clause(clause: Clause, language: str = "auto") -> Parsed:
    if clause.scope is None:
        return Parsed(reason="unresolved_scope")
    if len(clause.visible) > 1500:
        return Parsed(reason="syntax_budget")
    normalized = normalize_clause(clause.visible)
    alternatives = {}
    for dialect in (_PARSERS if language == "auto" else (language,)):
        parser = _PARSERS[dialect]
        builder = _Builder(clause, normalized, _CARDINALS[dialect])
        try:
            tree = parser.parse(normalized.text)
            _check_budget(tree)
            statement = builder.statement(tree)
            for expression, guard, exception, necessary in product(
                _expand(statement.expression), _expand(statement.guard), _expand(statement.exception),
                _expand(statement.necessary),
            ):
                option = replace(statement, expression=expression, guard=guard, exception=exception,
                                 necessary=necessary, source=clause.source)
                alternatives.setdefault(option.semantics(), option)
                if len(alternatives) > 16:
                    raise SyntaxBudget
        except UnexpectedInput:
            continue
        except SyntaxBudget:
            return Parsed(reason="syntax_budget")
    return Parsed(tuple(alternatives.values()), None if alternatives else "unsupported_clause")

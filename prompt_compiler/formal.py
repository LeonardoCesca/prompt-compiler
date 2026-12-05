from dataclasses import dataclass
from pathlib import Path

from lark import Lark, Transformer, UnexpectedInput, v_args

from .models import Span
from .source import Clause


@dataclass(frozen=True)
class Interval:
    minimum: int | None
    maximum: int | None

    def contains(self, number: int) -> bool:
        return (self.minimum is None or number >= self.minimum) and (
            self.maximum is None or number <= self.maximum
        )


@dataclass(frozen=True)
class Predicate:
    attribute: str
    requirement: Interval | bool | str


@dataclass(frozen=True)
class Instruction:
    source: Span
    output: Predicate
    input_words: Interval | None = None


@v_args(inline=True)
class _ToIR(Transformer):
    INT = int

    def exactly(self, value):
        return Interval(value, value)

    def at_most(self, value):
        return Interval(None, value)

    def at_least(self, value):
        return Interval(value, None)

    def less_than(self, value):
        return Interval(None, value - 1)

    def more_than(self, value):
        return Interval(value + 1, None)

    between = staticmethod(Interval)

    def count(self, bounds, unit):
        return Predicate(unit, bounds)

    def format(self, name):
        return Predicate("format", name)

    def feature(self, present, subject):
        return Predicate(subject, present)

    def conditional(self, guard, output):
        return guard, output

    def __default__(self, data, children, meta):
        if data.startswith("_"):
            return super().__default__(data, children, meta)
        if not children:
            return {"present": True, "absent": False}.get(data, str(data))
        raise ValueError(f"Unhandled grammar rule: {data}")


_PARSER = Lark(
    Path(__file__).with_name("constraints.lark").read_text(encoding="utf-8"),
    parser="lalr",
    transformer=_ToIR(),
)


def compile_clause(clause: Clause) -> Instruction | None:
    if not clause.global_scope:
        return None
    text = " ".join(clause.visible.rstrip(".!; ").casefold().split())
    try:
        parsed = _PARSER.parse(text)
    except UnexpectedInput:
        return None
    if isinstance(parsed, Predicate):
        return Instruction(clause.source, parsed)
    guard, output = parsed
    return Instruction(clause.source, output, guard)

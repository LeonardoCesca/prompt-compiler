from dataclasses import dataclass
from enum import StrEnum


class Status(StrEnum):
    PROVEN = "PROVEN"
    SUSPECTED = "SUSPECTED"
    UNKNOWN = "UNKNOWN"
    SUPPRESSED = "SUPPRESSED"


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    text: str
    line: int = 1
    column: int = 1

    @classmethod
    def from_text(cls, prompt: str, start: int, end: int) -> "Span":
        return cls(start, end, prompt[start:end], prompt.count("\n", 0, start) + 1,
                   start - prompt.rfind("\n", 0, start))

    def slice(self, start: int, end: int) -> "Span":
        prefix = self.text[:start]
        lines = prefix.count("\n")
        column = start - prefix.rfind("\n") if lines else self.column + start
        return Span(self.start + start, self.start + end, self.text[start:end], self.line + lines, column)


@dataclass(frozen=True)
class OutputExample:
    value: int | str | bool
    violates: Span


@dataclass(frozen=True)
class Counterexample:
    attribute: str
    input_words: int | None
    output_examples: tuple[OutputExample, ...] = ()


@dataclass(frozen=True)
class Finding:
    status: Status
    stage: str
    code: str
    spans: tuple[Span, ...]
    explanation: str
    suggestion: str
    counterexample: Counterexample | None = None

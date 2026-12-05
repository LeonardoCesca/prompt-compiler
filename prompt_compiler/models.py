from dataclasses import dataclass
from enum import StrEnum


class Status(StrEnum):
    PROVEN = "PROVEN"
    SUSPECTED = "SUSPECTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    text: str

    @classmethod
    def from_text(cls, prompt: str, start: int, end: int) -> "Span":
        return cls(start, end, prompt[start:end])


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

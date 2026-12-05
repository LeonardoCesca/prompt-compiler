import re
from dataclasses import dataclass
from enum import StrEnum

_LINE_BREAK = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")


def _position(text, ending):
    count, last = 0, 0
    for match in _LINE_BREAK.finditer(text, 0, ending):
        count += 1
        last = match.end()
    return count, last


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
        lines, ending = _position(prompt, start)
        return cls(start, end, prompt[start:end], lines + 1, start - ending + 1)

    def slice(self, start: int, end: int) -> "Span":
        lines, ending = _position(self.text, start)
        column = start - ending + 1 if lines else self.column + start
        return Span(self.start + start, self.start + end, self.text[start:end], self.line + lines, column)


@dataclass(frozen=True)
class Finding:
    status: Status
    stage: str
    code: str
    spans: tuple[Span, ...]
    explanation: str
    suggestion: str

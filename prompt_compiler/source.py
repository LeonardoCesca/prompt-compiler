import re
from dataclasses import dataclass
from unicodedata import combining, normalize

from .models import Span

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_MARKER = re.compile(r"^\s*(?:(?:[-*+]|[0-9]+[.)])\s+)?")
_HEADING = re.compile(r"^#{1,6}\s+")
_LITERAL = re.compile(r"`+[^`]*`+|\"(?:\\.|[^\"\\])*\"|“[^”]*”|‘[^’]*’|«[^»]*»|(?<!\w)'[^']*'(?!\w)")
_SEPARATOR = re.compile(r"[.!?;]+(?=\s|$)")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|p\.?\s*ex|por ex)\.$", re.IGNORECASE)
_QUOTE_END = {'"': '"', "“": "”", "‘": "’", "«": "»"}
_OPEN_QUOTE = re.compile(r'["“‘«]')
_GLOBAL_HEADINGS = {
    "instructions", "output requirements", "requirements", "task",
    "instruções", "requisitos de saída", "requisitos", "tarefa",
}
_CONDITIONAL = re.compile(r"^(?:if|when|se|quando|unless|a menos que)\b", re.IGNORECASE)
_SCOPE = re.compile(r"^(?:scope|escopo) ([\w-]+):?$", re.IGNORECASE)
_EXAMPLE = re.compile(r"^(?:examples?|exemplos?|sample(?: input| output)?|entrada de exemplo)\s*:", re.I)
_TIP = re.compile(r"^(?:otherwise|else|caso contrário|senão|except|exceto)\b", re.I)
_CONSEQUENT = re.compile(r",\s+\S|(?<!\d),\S|\b(?:then|então)\s+\S", re.I)


@dataclass(frozen=True)
class Clause:
    source: Span
    visible: str
    scope: str | None

    @property
    def global_scope(self) -> bool:
        return self.scope == "response"


@dataclass(frozen=True)
class Excluded:
    source: Span
    reason: str


@dataclass(frozen=True)
class Normalized:
    text: str
    offsets: tuple[tuple[int, int], ...]

    def span(self, source: Span, start: int, end: int) -> Span:
        return source.slice(self.offsets[start][0], self.offsets[end - 1][1])


def normalize_clause(visible: str) -> Normalized:
    parts, offsets = [], []
    start = index = 0
    limit = len(visible.rstrip(".!; \t\r\n"))
    while index < limit:
        start = index
        index += 1
        if visible[start].isspace():
            while index < limit and visible[index].isspace():
                index += 1
            unit = " "
        else:
            while index < limit and combining(visible[index]):
                index += 1
            unit = normalize("NFC", visible[start:index]).casefold().replace("’", "'")
        parts.append(unit)
        offsets.extend([(start, index)] * len(unit))
    return Normalized("".join(parts), tuple(offsets))


def _mask_literals(text: str) -> str:
    return _LITERAL.sub(lambda match: "_" * len(match[0]), text)


def segment(prompt: str) -> tuple[list[Clause], list[Excluded]]:
    clauses = []
    excluded = []
    offset = 0
    fence = ""
    fence_reason = "code"
    closing_quote = ""
    scope = "response"
    example = False
    json_depth = 0
    for line in prompt.splitlines(keepends=True):
        line_offset = offset
        offset += len(line)
        stripped = line.strip()
        line_span = Span.from_text(prompt, line_offset, line_offset + len(line.rstrip("\r\n")))
        delimiter = _FENCE.fullmatch(stripped)
        if fence:
            excluded.append(Excluded(line_span, fence_reason))
            if delimiter and delimiter[1].startswith(fence) and not delimiter[2].strip():
                fence = ""
            continue
        if delimiter:
            fence = delimiter[1]
            fence_reason = "json_contract" if delimiter[2].strip().casefold() == "json" else "code"
            excluded.append(Excluded(line_span, fence_reason))
            continue
        if stripped.startswith(">"):
            excluded.append(Excluded(line_span, "quotation"))
            continue
        if not stripped:
            continue
        if json_depth or stripped.startswith(("{", "[{")) and not stripped.startswith("{{"):
            masked = _mask_literals(stripped)
            json_depth = max(0, json_depth + masked.count("{") + masked.count("[")
                             - masked.count("}") - masked.count("]"))
            excluded.append(Excluded(line_span, "json_contract"))
            continue

        start = _MARKER.match(line).end()
        content = line[start:].rstrip()
        boundary = 0
        if closing_quote:
            end = content.find(closing_quote)
            if end < 0:
                excluded.append(Excluded(line_span, "quotation"))
                continue
            boundary = end + 1
            closing_quote = ""
        visible = "_" * boundary + _mask_literals(content[boundary:])
        unclosed = _OPEN_QUOTE.search(visible)
        if unclosed:
            closing_quote = _QUOTE_END[unclosed[0]]
            visible = visible[:unclosed.start()] + "_" * (len(visible) - unclosed.start())

        heading = _HEADING.match(visible)
        name = (visible[heading.end():] if heading else visible).rstrip(":").casefold()
        if name in _GLOBAL_HEADINGS and (heading or visible.endswith(":")):
            scope = "response"
            example = False
            continue
        named = _SCOPE.fullmatch(name) if heading or visible.endswith(":") else None
        if named:
            scope = named[1]
            example = False
            continue
        if _EXAMPLE.match(visible) or (heading and name in {"examples", "exemplos", "example", "exemplo"}):
            example = True
        if example:
            excluded.append(Excluded(line_span, "example"))
            continue
        if heading or visible.endswith(":"):
            scope = None
        segments = []
        boundary = 0
        inside_condition = bool(_CONDITIONAL.match(visible))
        for separator in _SEPARATOR.finditer(visible):
            if inside_condition and ";" in separator[0]:
                continue
            if _ABBREVIATION.search(visible, boundary, separator.end()):
                continue
            segments.append((boundary, separator.end()))
            boundary = separator.end()
            inside_condition = bool(_CONDITIONAL.match(visible[boundary:].lstrip()))
        segments.append((boundary, len(content)))

        for left, right in segments:
            fragment = content[left:right]
            left += len(fragment) - len(fragment.lstrip())
            fragment = content[left:right]
            right = left + len(fragment.rstrip())
            if not re.search(r"[^\W_]", visible[left:right]):
                if left < right and "_" in visible[left:right]:
                    span = Span.from_text(prompt, line_offset + start + left, line_offset + start + right)
                    excluded.append(Excluded(span, "quotation"))
                continue
            source = Span.from_text(prompt, line_offset + start + left, line_offset + start + right)
            current = Clause(source, visible[left:right], scope)
            if clauses:
                previous = clauses[-1]
                gap = prompt[previous.source.end:source.start]
                prior = previous.visible.casefold()
                wraps = gap.isspace() and len(gap.splitlines()) == 1 and previous.source.line < source.line
                condition_open = _CONDITIONAL.match(prior) and (
                    not _CONSEQUENT.search(prior) or prior.rstrip(".! ").endswith((" then", " então"))
                )
                continuation = condition_open or (
                    prior.startswith(("considere ", "define ")) and
                    current.visible.casefold().startswith(("com ", "as ", "como "))
                )
                if previous.scope == scope and ((wraps and continuation) or (gap.isspace() and _TIP.match(current.visible))):
                    joined = Span.from_text(prompt, previous.source.start, source.end)
                    clauses[-1] = Clause(joined, previous.visible + gap + current.visible, scope)
                    continue
            clauses.append(current)
    return clauses, excluded


def split_clauses(prompt: str) -> list[Clause]:
    return segment(prompt)[0]

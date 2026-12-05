import re
from dataclasses import dataclass

from .models import Span


_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_MARKER = re.compile(r"^\s*(?:(?:[-*+]|[0-9]+[.)])\s+)?")
_HEADING = re.compile(r"^#{1,6}\s+")
_LITERAL = re.compile(r"`+[^`]*`+|\"[^\"]*\"|“[^”]*”|‘[^’]*’|«[^»]*»|(?<!\w)'[^']*'(?!\w)")
_SEPARATOR = re.compile(r"[.!?;]+(?=\s|$)")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|p\.?\s*ex|por ex)\.$", re.IGNORECASE)
_QUOTE_END = {'"': '"', "“": "”", "‘": "’", "«": "»"}
_OPEN_QUOTE = re.compile(r'["“‘«]')
_GLOBAL_HEADINGS = {
    "instructions", "output requirements", "requirements", "task",
    "instruções", "requisitos de saída", "requisitos", "tarefa",
}
_CONDITIONAL = re.compile(r"^(?:if|se|unless|a menos que)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Clause:
    source: Span
    visible: str
    global_scope: bool


def _mask_literals(text: str) -> str:
    return _LITERAL.sub(lambda match: "_" * len(match[0]), text)


def split_clauses(prompt: str) -> list[Clause]:
    clauses = []
    offset = 0
    fence = ""
    closing_quote = ""
    global_scope = True
    for line in prompt.splitlines(keepends=True):
        line_offset = offset
        offset += len(line)
        stripped = line.strip()
        delimiter = _FENCE.fullmatch(stripped)
        if fence:
            if delimiter and delimiter[1].startswith(fence) and not delimiter[2].strip():
                fence = ""
            continue
        if delimiter:
            fence = delimiter[1]
            continue
        if not stripped or stripped.startswith(">"):
            continue

        start = _MARKER.match(line).end()
        content = line[start:].rstrip()
        boundary = 0
        if closing_quote:
            end = content.find(closing_quote)
            if end < 0:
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
            global_scope = True
            continue
        if heading or visible.endswith(":"):
            global_scope = False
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
                continue
            source = Span.from_text(prompt, line_offset + start + left, line_offset + start + right)
            clauses.append(Clause(source, visible[left:right], global_scope))

        if _CONDITIONAL.match(visible) and visible.endswith(","):
            global_scope = False
    return clauses

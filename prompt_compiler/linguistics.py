import json
import re
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

import spacy
from spacy.matcher import PhraseMatcher

from .models import Finding, Span, Status
from .source import Clause

_RULES = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf-8"))
_PATTERNS = {
    name: re.compile(rule["pattern"], re.IGNORECASE)
    for name, rule in _RULES.items()
    if "pattern" in rule
}
_NEGATION = re.compile(r"\b(?:not|don't|never|não|nunca)\b[^.!?;]*$", re.IGNORECASE)
_QUANTIFIED = re.compile(r"\b(?:exactly|exatamente)\s+(?:[0-9]+|one|two|three|four|five|um|uma|dois|duas|três|quatro|cinco)\b", re.I)
_EXAMPLE_COUNT = {"some examples", "a few examples", "alguns exemplos", "poucos exemplos"}
_RELEVANT = re.compile(r"^(?:report|list|reporte|liste)\s+((?:relevant problems|problemas relevantes))\b", re.I)
_NLP = spacy.blank("xx")
_MATCHER = PhraseMatcher(_NLP.vocab, attr="LOWER")
_MATCHER.add("vague_language", [_NLP.make_doc(text) for text in _RULES["vague_language"]["phrases"]])
_TOKENIZER_LOCK = Lock()
_TONES = {
    phrase: side
    for side, phrases in enumerate(_RULES["tone_conflict"]["opposites"])
    for phrase in phrases
}


@dataclass(frozen=True)
class LanguageFindings:
    lexical: list[Finding]
    syntactic: list[Finding]
    semantic: list[Finding]


def _finding(code: str, stage: str, language: str, *spans: Span) -> Finding:
    explanation, suggestion = _RULES[code][language]
    return Finding(Status.SUSPECTED, stage, code, spans, explanation, suggestion)


def language_message(code: str, locale: str) -> tuple[str, str] | None:
    return tuple(_RULES[code][locale]) if code in _RULES else None


def _subspan(clause: Clause, start: int, end: int) -> Span:
    return clause.source.slice(start, end)


def inspect_language(clauses: list[Clause], language: str, defined=frozenset()) -> LanguageFindings:
    lexical, syntactic, semantic = [], [], []
    tones = {}
    for index, clause in enumerate(clauses):
        visible = clause.visible
        # spaCy updates its shared vocabulary while tokenizing.
        with _TOKENIZER_LOCK:
            doc = _NLP.make_doc(visible)
            matches = _MATCHER(doc, as_spans=True)
        for match in sorted(matches, key=lambda item: (item.start_char, item.end_char)):
            if match.text.casefold() in _EXAMPLE_COUNT and _QUANTIFIED.search(visible, match.end_char):
                continue
            if not _NEGATION.search(visible[:match.start_char]):
                evidence = _subspan(clause, match.start_char, match.end_char)
                lexical.append(_finding("vague_language", "lexical", language, evidence))
        relevant = _RELEVANT.match(visible)
        if relevant and (clause.scope, "property.problem.relevant") not in defined:
            span = _subspan(clause, *relevant.span(1))
            lexical.append(_finding("undefined_criterion", "lexical", language, span))

        for code, pattern in _PATTERNS.items():
            if code == "undefined_reference" and index != 0:
                continue
            for match in pattern.finditer(visible):
                if code == "incomplete_conditional" and match.end() == len(visible):
                    if index + 1 < len(clauses) and visible.rstrip(".! ").endswith((",", " then", " então")):
                        continue
                evidence = _subspan(clause, match.start(), match.end())
                syntactic.append(_finding(code, "syntactic", language, evidence))

        normalized = " ".join(visible.rstrip(".!; ").casefold().split())
        if clause.global_scope and normalized in _TONES:
            tones.setdefault(_TONES[normalized], clause.source)

    if len(tones) == 2:
        evidence = sorted(tones.values(), key=lambda span: span.start)
        semantic.append(_finding("tone_conflict", "semantic", language, *evidence))
    return LanguageFindings(lexical, syntactic, semantic)

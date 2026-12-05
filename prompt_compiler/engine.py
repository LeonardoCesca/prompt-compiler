import json
from dataclasses import asdict, dataclass

from .formal import Instruction, compile_clause
from .linguistics import inspect_language
from .models import Finding, Status
from .solver import verify
from .source import split_clauses


MAX_PROMPT_LENGTH = 12_000
MAX_CLAUSES = 200


class PromptLimitError(ValueError):
    """The prompt exceeds the analysis input budget."""


_CONFLICTS = {"contradiction", "conditional_conflict"}
_MESSAGES = {
    "en": {
        "contradiction": (
            "Z3 proved that no value for this output attribute can satisfy the highlighted constraints.",
            "Adjust the conflicting bounds or select one output requirement so the constraints can coexist.",
        ),
        "conditional_conflict": (
            "Z3 found a reachable input word count for which the highlighted constraints have no joint solution.",
            "Give the active rules compatible requirements, or narrow their conditions so they do not overlap.",
        ),
        "unreachable_condition": (
            "Z3 proved that no nonnegative input word count can satisfy this condition.",
            "Change the input word bounds so that at least one nonnegative count is possible.",
        ),
        "unsupported_clause": (
            "This clause has no supported formal interpretation.",
            "For a checkable requirement, use a standalone directive such as “Use at most 80 words.”",
        ),
        "verification_incomplete": (
            "The solver did not reach a formal verdict for these constraints.",
            "Check a smaller group of constraints or simplify the conditions.",
        ),
    },
    "pt": {
        "contradiction": (
            "O Z3 provou que nenhum valor desse atributo da saída satisfaz as restrições destacadas.",
            "Ajuste os limites em conflito ou escolha um requisito de saída para que as restrições possam coexistir.",
        ),
        "conditional_conflict": (
            "O Z3 encontrou uma contagem possível de palavras da entrada que ativa restrições sem solução conjunta.",
            "Torne compatíveis os requisitos ativos ou ajuste as condições para evitar a sobreposição.",
        ),
        "unreachable_condition": (
            "O Z3 provou que nenhuma contagem não negativa de palavras da entrada satisfaz esta condição.",
            "Ajuste os limites da entrada para admitir pelo menos uma contagem não negativa.",
        ),
        "unsupported_clause": (
            "Esta cláusula ficou sem uma interpretação formal suportada.",
            "Para verificar um requisito, use uma instrução independente, como “Use no máximo 80 palavras.”",
        ),
        "verification_incomplete": (
            "O solver ficou sem um veredito formal para estas restrições.",
            "Verifique um grupo menor de restrições ou simplifique as condições.",
        ),
    },
}


@dataclass(frozen=True)
class Report:
    language: str
    clause_count: int
    formal_instructions: tuple[Instruction, ...]
    findings: tuple[Finding, ...]

    @property
    def coverage(self) -> float | None:
        return len(self.formal_instructions) / self.clause_count if self.clause_count else None

    @property
    def ambiguities(self) -> int:
        return sum(f.status is Status.SUSPECTED and f.stage in {"lexical", "syntactic"} for f in self.findings)

    @property
    def contradictions(self) -> int:
        return sum(f.status is Status.PROVEN and f.code in _CONFLICTS for f in self.findings)

    @property
    def quality_score(self) -> int | None:
        if self.coverage is None:
            return None
        proven = sum(f.status is Status.PROVEN for f in self.findings)
        suspected = sum(f.status is Status.SUSPECTED for f in self.findings)
        return max(0, round(70 + 30 * self.coverage) - 25 * proven - 8 * suspected)

    def to_json(self) -> str:
        return json.dumps(
            {
                "schema_version": 1,
                **asdict(self),
                "metrics": {
                    "prompt_quality_score": self.quality_score,
                    "formal_coverage": self.coverage,
                    "ambiguities": self.ambiguities,
                    "proven_contradictions": self.contradictions,
                },
            },
            ensure_ascii=False,
            indent=2,
        )


def analyze(prompt: str, language: str = "en") -> Report:
    messages = _MESSAGES[language]
    if len(prompt) > MAX_PROMPT_LENGTH:
        raise PromptLimitError(f"Maximum prompt length: {MAX_PROMPT_LENGTH} characters.")
    clauses = split_clauses(prompt)
    if len(clauses) > MAX_CLAUSES:
        raise PromptLimitError(f"Maximum analyzed clauses: {MAX_CLAUSES}.")
    language_findings = inspect_language(clauses, language)

    instructions = []
    unknown = []
    for clause in clauses:
        instruction = compile_clause(clause)
        if instruction is None:
            code = "unsupported_clause"
            unknown.append(Finding(Status.UNKNOWN, "formalization", code, (clause.source,), *messages[code]))
        else:
            instructions.append(instruction)

    mathematical = []
    for result in verify(instructions):
        status = Status.UNKNOWN if result.code == "verification_incomplete" else Status.PROVEN
        mathematical.append(Finding(
            status, "verification", result.code, result.spans,
            *messages[result.code], counterexample=result.counterexample,
        ))
    mathematical.sort(key=lambda finding: finding.spans[0].start)
    findings = (
        mathematical + language_findings.semantic + language_findings.syntactic
        + language_findings.lexical + unknown
    )
    return Report(language, len(clauses), tuple(instructions), tuple(findings))

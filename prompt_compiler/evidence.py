from dataclasses import dataclass

from .models import Span, Status
from .reasoning import Evidence
from .reporting import FindingView, InstructionView


@dataclass(frozen=True)
class Candidate:
    code: str
    classification: Status
    ids: tuple[str, ...]
    spans: tuple[Span, ...]
    explanation: str
    recommendation: str
    alternatives: tuple[str, ...] = ()
    proof: Evidence | None = None


@dataclass(frozen=True)
class Suppression:
    candidate: Candidate
    reason: str
    classification: Status = Status.SUPPRESSED


_UNSAT_CODES = {
    "contradiction", "conditional_conflict", "unreachable_condition", "impossible_context", "priority_conflict",
}
CONFLICT_CODES = {"contradiction", "conditional_conflict", "priority_conflict"}


def _admissible(candidate: Candidate, prompt: str, instructions: dict[str, InstructionView]) -> bool:
    ids = set(candidate.ids)
    if not ids or ids - instructions.keys() or not candidate.spans:
        return False
    if any(not (0 <= span.start < span.end <= len(prompt)) or prompt[span.start:span.end] != span.text
           for span in candidate.spans):
        return False
    if any(not any(instructions[identifier].source.start <= span.start < span.end <= instructions[identifier].source.end
                   for identifier in ids) for span in candidate.spans):
        return False
    if candidate.classification is not Status.PROVEN:
        return candidate.classification is not Status.SUPPRESSED
    proof = candidate.proof
    if proof is None or proof.method != "z3" or not proof.constraints:
        return False
    if len({instructions[identifier].scope for identifier in ids}) != 1:
        return False
    if any(line.instruction_id not in ids or not line.smt for line in proof.constraints):
        return False
    if not set(proof.unsat_core) <= ids:
        return False
    if candidate.code == "coverage_gap":
        return proof.result == "SAT" and proof.context_witness is not None
    if candidate.code not in _UNSAT_CODES or proof.result != "UNSAT" or not proof.unsat_core:
        return False
    return candidate.code != "conditional_conflict" or bool(proof.context_witness)


def gate(candidates: list[Candidate], prompt: str, instructions: dict[str, InstructionView]):
    kept, suppressed, seen = [], [], set()
    order = {Status.PROVEN: 0, Status.SUSPECTED: 1, Status.UNKNOWN: 2, Status.SUPPRESSED: 3}
    for item in sorted(candidates, key=lambda item: (order[item.classification], item.ids, item.code)):
        identity = (item.code, item.ids, tuple((span.start, span.end) for span in item.spans))
        if identity in seen:
            suppressed.append(Suppression(item, "duplicate"))
            continue
        if not _admissible(item, prompt, instructions):
            suppressed.append(Suppression(item, "missing_or_inconsistent_evidence"))
            continue
        seen.add(identity)
        kept.append(FindingView(
            id=f"F{len(kept) + 1:03}", category=item.code.upper(), classification=item.classification,
            severity={Status.PROVEN: "critical", Status.SUSPECTED: "warning", Status.UNKNOWN: "info"}[item.classification],
            instruction_ids=item.ids, evidence=item.spans, explanation=item.explanation,
            recommendation=item.recommendation, alternatives=item.alternatives, verification=item.proof,
        ))
    return tuple(kept), tuple(suppressed)

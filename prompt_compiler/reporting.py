import json
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import Span, Status
from .reasoning import Evidence
from .semantics import Rule, Symbol
from .source import Excluded
from .syntax import GRAMMAR_VERSION, Statement

ENGINE_VERSION = "2.1.0"
RULES_VERSION = "2.0.0"
GRAMMAR_HASH = sha256(b"\0".join(
    path.read_bytes().replace(b"\r\n", b"\n")
    for path in sorted(Path(__file__).with_name("grammars").iterdir())
    if path.suffix in {".lark", ".json"}
)).hexdigest()
RULES_HASH = sha256(Path(__file__).with_name("rules.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Metadata(Contract):
    engine_version: str = ENGINE_VERSION
    grammar_version: str = GRAMMAR_VERSION
    rules_version: str = RULES_VERSION
    grammar_hash: str = GRAMMAR_HASH
    rules_hash: str = RULES_HASH
    language: Literal["en", "pt", "auto"]
    locale: Literal["en", "pt"]
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    solver_config: dict[str, int]


class InstructionView(Contract):
    id: str
    source: Span
    scope: str | None
    interpretation: Literal["FORMALIZED", "PARTIAL", "UNKNOWN"]
    reason: str | None = None
    ast: tuple[Statement, ...] = ()
    semantic: Rule | None = None


class FindingView(Contract):
    id: str
    category: str
    classification: Status
    severity: Literal["critical", "warning", "info"]
    instruction_ids: tuple[str, ...]
    evidence: tuple[Span, ...]
    explanation: str
    recommendation: str
    alternatives: tuple[str, ...] = ()
    verification: Evidence | None = None

    @model_validator(mode="after")
    def verified_classification(self):
        if self.classification == Status.SUPPRESSED:
            raise ValueError("Suppressed findings belong to internal diagnostics.")
        if self.classification == Status.PROVEN:
            proof = self.verification
            expected = "SAT" if self.category == "COVERAGE_GAP" else "UNSAT"
            if not proof or proof.method != "z3" or proof.result != expected or not proof.constraints:
                raise ValueError("Proven findings require matching solver evidence.")
            if expected == "UNSAT" and not proof.unsat_core:
                raise ValueError("An UNSAT finding requires a traceable core.")
        return self


class Summary(Contract):
    total_instructions: int
    formalized_instructions: int
    partially_interpreted: int
    formal_coverage: float | None
    proven_conflicts: int
    proven_findings: int
    suspected_findings: int
    unknown_instructions: int
    excluded_blocks: int
    verification_status: Literal["SAT", "UNSAT", "PARTIAL", "UNKNOWN", "NOT_RUN"]


class GraphNode(Contract):
    id: str
    label: str
    kind: str
    instruction_ids: tuple[str, ...] = ()


class GraphEdge(Contract):
    source: str
    target: str
    relation: str
    instruction_id: str | None = None


class LogicGraph(Contract):
    nodes: tuple[GraphNode, ...] = ()
    edges: tuple[GraphEdge, ...] = ()


class ScopeView(Contract):
    name: str
    symbols: tuple[Symbol, ...]
    checks: tuple[Evidence, ...]
    redundant_rules: tuple[tuple[str, ...], ...] = ()


class Report(Contract):
    schema_version: int = 2
    metadata: Metadata
    summary: Summary
    findings: tuple[FindingView, ...]
    unknown_instructions: tuple[str, ...]
    instructions: tuple[InstructionView, ...]
    excluded: tuple[Excluded, ...]
    scopes: tuple[ScopeView, ...]
    logic_graph: LogicGraph

    @model_validator(mode="after")
    def consistent_references(self):
        ids = {instruction.id for instruction in self.instructions}
        if len(ids) != self.summary.total_instructions or len(ids) != len(self.instructions):
            raise ValueError("Instruction IDs must be unique and counted in the summary.")
        expected = tuple(item.id for item in self.instructions if item.interpretation != "FORMALIZED")
        if self.unknown_instructions != expected or len(expected) != self.summary.unknown_instructions:
            raise ValueError("Unknown instruction IDs must match the interpretations.")
        for finding in self.findings:
            if not finding.instruction_ids or set(finding.instruction_ids) - ids:
                raise ValueError("Each finding must refer to existing instructions.")
        return self

    @property
    def coverage(self):
        return self.summary.formal_coverage

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))

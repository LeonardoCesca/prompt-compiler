from collections.abc import Callable
from hashlib import sha256

from .evidence import CONFLICT_CODES, Candidate, gate
from .linguistics import inspect_language, language_message
from .logic_graph import build_graph
from .models import Status
from .reasoning import SOLVER_RESOURCE_LIMIT, SOLVER_TIMEOUT_MS, verify
from .reporting import InstructionView, Metadata, Report, ScopeView, Summary
from .semantics import Entry, resolve
from .source import segment
from .syntax import parse_clause

MAX_PROMPT_LENGTH = 12_000
MAX_CLAUSES = 200
STAGES = ("parsing", "semantics", "constraints", "reasoning", "evidence", "report")


class PromptLimitError(ValueError):
    """The prompt exceeds the analysis input budget."""


class PromptEncodingError(ValueError):
    """The prompt contains an invalid Unicode code point."""


_COPY = {
    "en": {
        "contradiction": ("No decision satisfies these constraints together in the declared scope.",
                          "Align the requirements or specify the contexts where each one applies.",
                          ("Relax one bound or change one required value.", "Define disjoint conditions for the requirements.")),
        "conditional_conflict": ("The stated context is allowed, and no decision satisfies this set of obligations there.",
                                 "Decide which obligations should apply in the shown context.",
                                 ("Add an explicit exception to one obligation.", "Change a requirement or make the conditions disjoint.")),
        "unreachable_condition": ("The condition cannot hold under the formalized premises.",
                                  "Correct the condition or revise the premises.", ()),
        "impossible_context": ("No context satisfies the specified premises together.",
                               "Revise one premise or put the premises in explicitly distinct scopes.", ()),
        "priority_conflict": ("The declared strict precedence relations cannot all be true.",
                              "Remove or reverse a precedence edge to make an acyclic order.", ()),
        "coverage_gap": ("The allowed context shown here activates none of the rules listed for completeness.",
                         "Add a rule for this context or narrow the declared domain.", ()),
        "verification_incomplete": ("The solver did not establish a verdict within the available configuration.",
                                    "Reduce the number of interacting conditions or narrow the scope.", ()),
        "formal_ambiguity": ("The recognized groupings have different consequences for the assignment shown.",
                             "Add parentheses to select the intended grouping.", ()),
        "unsupported_clause": ("The selected grammar has no formal interpretation for this clause.",
                               "Use a standalone requirement or explicitly named symbolic conditions.", ()),
        "unresolved_scope": ("The scope could not be resolved from this heading or clause.",
                             "Name the scope explicitly and separate its instructions.", ()),
        "syntax_budget": ("The clause exceeds the syntax depth, size, or alternative limit.",
                          "Split it into smaller named conditions.", ()),
        "undefined_symbol": ("A referenced symbol has no declaration or supported symbolic form.",
                             "Declare its role and type in this scope.", ()),
        "incompatible_type": ("A symbol and operator have incompatible types.",
                              "Use a Boolean test or a numerical comparison that matches the declared type.", ()),
        "incompatible_declaration": ("The declarations assign incompatible roles or types in this scope.",
                                     "Use one consistent type and role for each symbol.", ()),
        "context_dependency": ("This context premise or completeness check depends on a decision symbol.",
                               "Declare an independent context condition.", ()),
        "unresolved_priority": ("An applicable priority could not be resolved in this scope.",
                                "Identify both obligations explicitly and check their precedence.", ()),
        "duplicate_rule": ("The same rule name refers to multiple instructions in this scope.",
                           "Assign distinct names to the rules.", ()),
        "undefined_rule": ("A completeness requirement refers to a rule this scope could not resolve.",
                           "Use the name of a defined rule in the same scope.", ()),
        "multiple_interpretations": ("The recognized interpretations could not be reduced to one meaning.",
                                     "Make the grouping or qualifier explicit.", ()),
        "inconclusive_interpretation": ("The solver could not establish equivalence between interpretations.",
                                        "Choose an explicit grouping.", ()),
    },
    "pt": {
        "contradiction": ("Nenhuma decisão satisfaz em conjunto estas restrições no escopo declarado.",
                          "Torne os requisitos compatíveis ou especifique em quais contextos cada um se aplica.",
                          ("Relaxe um limite ou altere um valor obrigatório.", "Defina condições disjuntas para os requisitos.")),
        "conditional_conflict": ("O contexto indicado é permitido e nenhuma decisão satisfaz estas obrigações nele.",
                                 "Decida quais obrigações devem valer no contexto indicado.",
                                 ("Adicione uma exceção explícita a uma obrigação.", "Altere um requisito ou torne as condições disjuntas.")),
        "unreachable_condition": ("A condição é impossível sob as premissas formalizadas.",
                                  "Corrija a condição ou revise as premissas.", ()),
        "impossible_context": ("Nenhum contexto satisfaz simultaneamente as premissas especificadas.",
                               "Revise uma premissa ou declare escopos distintos.", ()),
        "priority_conflict": ("As relações de precedência estrita declaradas são incompatíveis.",
                              "Remova ou inverta uma relação para eliminar o ciclo de precedência.", ()),
        "coverage_gap": ("O contexto permitido em evidência não ativa nenhuma das regras listadas para completude.",
                         "Adicione uma regra para esse contexto ou restrinja o domínio declarado.", ()),
        "verification_incomplete": ("O solver ficou sem um resultado na configuração disponível.",
                                    "Reduza o número de condições que interagem ou restrinja o escopo.", ()),
        "formal_ambiguity": ("Os agrupamentos reconhecidos têm consequências diferentes para os valores exibidos.",
                             "Use parênteses para indicar o agrupamento pretendido.", ()),
        "unsupported_clause": ("A gramática selecionada ficou sem uma interpretação formal para esta cláusula.",
                               "Use um requisito independente ou condições simbólicas com nomes explícitos.", ()),
        "unresolved_scope": ("O escopo desta cláusula ou seção ficou indefinido.",
                             "Nomeie o escopo explicitamente e separe as instruções correspondentes.", ()),
        "syntax_budget": ("A cláusula excede o limite de profundidade, tamanho ou alternativas da gramática.",
                          "Divida a cláusula em condições menores e nomeadas.", ()),
        "undefined_symbol": ("Um símbolo referenciado está sem declaração ou forma simbólica suportada.",
                             "Declare o papel e o tipo dele neste escopo.", ()),
        "incompatible_type": ("O símbolo e o operador usam tipos incompatíveis.",
                              "Use um teste booleano ou uma comparação numérica compatível com o tipo declarado.", ()),
        "incompatible_declaration": ("As declarações atribuem papéis ou tipos incompatíveis no mesmo escopo.",
                                     "Use um papel e um tipo consistentes para cada símbolo.", ()),
        "context_dependency": ("A premissa ou a verificação de completude depende de um símbolo de decisão.",
                               "Declare uma condição de contexto independente.", ()),
        "unresolved_priority": ("Uma prioridade aplicável ficou sem resolução no escopo.",
                                "Identifique as duas obrigações e verifique a ordem de precedência.", ()),
        "duplicate_rule": ("O mesmo nome identifica mais de uma instrução no escopo.",
                           "Use nomes distintos para as regras.", ()),
        "undefined_rule": ("O requisito de completude faz referência a uma regra não resolvida no escopo.",
                           "Use o nome de uma regra definida no mesmo escopo.", ()),
        "multiple_interpretations": ("As interpretações reconhecidas ficaram sem um significado único.",
                                     "Indique o agrupamento ou qualificador explicitamente.", ()),
        "inconclusive_interpretation": ("O solver ficou sem uma conclusão sobre a equivalência das interpretações.",
                                        "Indique um agrupamento explícito.", ()),
    },
}


def describe(code: str, locale: str) -> tuple[str, str, tuple[str, ...]]:
    message = language_message(code, locale)
    return (*message, ()) if message else _COPY[locale][code]


def analyze(
    prompt: str, language: str = "auto", *, locale: str | None = None,
    progress: Callable[[str, str], None] | None = None, timeout_ms: int = SOLVER_TIMEOUT_MS,
) -> Report:
    if language not in {"auto", "en", "pt"} or locale not in {None, "en", "pt"}:
        raise ValueError("Choose en, pt, or auto for the grammar and en or pt for the locale.")
    locale = locale or ("pt" if language == "pt" else "en")
    if len(prompt) > MAX_PROMPT_LENGTH:
        raise PromptLimitError(f"Maximum prompt length: {MAX_PROMPT_LENGTH} characters.")
    try:
        prompt_bytes = prompt.encode("utf-8")
    except UnicodeEncodeError as error:
        raise PromptEncodingError("The prompt must be valid Unicode.") from error

    def advance(stage, state="complete"):
        if progress:
            progress(stage, state)

    clauses, excluded = segment(prompt)
    if len(clauses) > MAX_CLAUSES:
        raise PromptLimitError(f"Maximum analyzed clauses: {MAX_CLAUSES}.")
    entries = [Entry(f"I{index:03}", clause, parse_clause(clause, language))
               for index, clause in enumerate(clauses, 1)]
    advance("parsing", "partial" if any(entry.parsed.reason for entry in entries) else "complete")
    scopes = resolve(entries)
    interpretations = {item.entry.id: item for scope in scopes for item in scope.interpretations}
    advance("semantics", "partial" if any(not item.options for item in interpretations.values()) else "complete")
    checked = verify(scopes, timeout_ms, on_compiled=lambda: advance("constraints"))
    rules = {identifier: rule for scope in checked for identifier, rule in scope.rules.items()}
    verdicts = [verdict for scope in checked for verdict in scope.verdicts]
    inconclusive = any(verdict.proof.result == "UNKNOWN" for verdict in verdicts)
    advance("reasoning", "partial" if inconclusive else "complete")
    instructions = {}
    for entry in entries:
        resolved = interpretations[entry.id]
        semantic = rules.get(entry.id)
        status = "FORMALIZED" if semantic else "PARTIAL" if entry.parsed.alternatives else "UNKNOWN"
        instructions[entry.id] = InstructionView(
            id=entry.id, source=entry.clause.source, scope=entry.clause.scope, interpretation=status,
            reason=resolved.reason, ast=entry.parsed.alternatives, semantic=semantic,
        )
    candidates = []
    for verdict in verdicts:
        status = {"formal_ambiguity": Status.SUSPECTED, "verification_incomplete": Status.UNKNOWN}.get(
            verdict.code, Status.PROVEN,
        )
        spans = tuple(instructions[identifier].source for identifier in verdict.ids)
        candidates.append(Candidate(verdict.code, status, verdict.ids, spans,
                                    *describe(verdict.code, locale), proof=verdict.proof))
    definitions = {(rule.statement.scope, rule.statement.name) for rule in rules.values()
                   if rule.statement.kind == "definition"}
    linguistic = inspect_language(clauses, locale, definitions)
    for finding in linguistic.lexical + linguistic.syntactic + linguistic.semantic:
        ids = tuple(entry.id for entry in entries if any(
            entry.clause.source.start <= span.start < span.end <= entry.clause.source.end for span in finding.spans
        ))
        candidates.append(Candidate(finding.code, finding.status, ids, finding.spans,
                                    finding.explanation, finding.suggestion))
    findings, suppressed = gate(candidates, prompt, instructions)
    declined = [item.candidate for item in suppressed
                if item.candidate.classification is Status.PROVEN and item.reason != "duplicate"]
    if declined:
        # Report a failed evidence check as inconclusive without exposing the rejected candidate.
        declined_ids = tuple(sorted({identifier for item in declined for identifier in item.ids if identifier in instructions}))
        if declined_ids:
            code = "verification_incomplete"
            sources = tuple(instructions[identifier].source for identifier in declined_ids)
            candidates.append(Candidate(code, Status.UNKNOWN, declined_ids, sources, *describe(code, locale)))
            findings, _ = gate(candidates, prompt, instructions)
            inconclusive = True
    advance("evidence", "partial" if declined else "complete")
    documents = tuple(instructions.values())
    unknown = tuple(item.id for item in documents if item.interpretation != "FORMALIZED")
    proven = tuple(item for item in findings if item.classification is Status.PROVEN)
    formalized = len(documents) - len(unknown)
    outcome = "NOT_RUN"
    if inconclusive:
        outcome = "PARTIAL" if proven or any(scope.checks for scope in checked) else "UNKNOWN"
    elif any(item.category in {"CONTRADICTION", "IMPOSSIBLE_CONTEXT", "PRIORITY_CONFLICT"} for item in proven):
        outcome = "UNSAT"
    elif any(scope.checks for scope in checked):
        outcome = "SAT"
    report = Report(
        metadata=Metadata(language=language, locale=locale,
                          input_hash=sha256(prompt_bytes).hexdigest(),
                          solver_config={"timeout_ms": timeout_ms, "rlimit": SOLVER_RESOURCE_LIMIT, "random_seed": 0}),
        summary=Summary(
            total_instructions=len(documents), formalized_instructions=formalized,
            partially_interpreted=sum(item.interpretation == "PARTIAL" for item in documents),
            formal_coverage=formalized / len(documents) if documents else None,
            proven_conflicts=sum(item.category.lower() in CONFLICT_CODES for item in proven), proven_findings=len(proven),
            suspected_findings=sum(item.classification is Status.SUSPECTED for item in findings),
            unknown_instructions=len(unknown), excluded_blocks=len(excluded), verification_status=outcome,
        ),
        findings=findings, unknown_instructions=unknown, instructions=documents, excluded=tuple(excluded),
        scopes=tuple(ScopeView(name=scope.scope.name, symbols=tuple(scope.scope.symbols.values()),
                               checks=tuple(scope.checks), redundant_rules=tuple(scope.observations)) for scope in checked),
        logic_graph=build_graph(documents, findings),
    )
    advance("report")
    return report

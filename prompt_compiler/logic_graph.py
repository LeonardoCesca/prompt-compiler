from .models import Status
from .reporting import FindingView, GraphEdge, GraphNode, InstructionView, LogicGraph
from .syntax import references


def build_graph(instructions: tuple[InstructionView, ...], findings: tuple[FindingView, ...]) -> LogicGraph:
    nodes = {}
    edges = set()
    for item in instructions:
        rule = item.semantic
        if rule is None:
            continue
        expression = rule.constraint
        kind = rule.statement.kind
        if kind == "rule":
            kind = {
                "MAY": "permission", "SHOULD": "recommendation",
                "MUST": "prohibition" if expression.op == "not" else "obligation",
            }[rule.statement.modality]
        nodes[item.id] = GraphNode(id=item.id, label=rule.statement.name or item.id, kind=kind,
                                   instruction_ids=(item.id,))
        for qualifier, relation in ((rule.statement.guard, "activation"), (rule.statement.exception, "exception"),
                                    (rule.statement.necessary, "dependency"),
                                    (rule.guard if rule.evidence else None, "priority_guard")):
            if qualifier:
                for name in sorted(references(qualifier)):
                    symbol = f"{item.scope}/{name}"
                    nodes.setdefault(symbol, GraphNode(id=symbol, label=name.upper() if len(name) == 1 else name,
                                                       kind="condition"))
                    edges.add((symbol, item.id, relation, item.id))
        if expression:
            for name in sorted(references(expression)):
                symbol = f"{item.scope}/{name}"
                nodes.setdefault(symbol, GraphNode(id=symbol, label=name.upper() if len(name) == 1 else name,
                                                   kind="predicate" if "." in name else "action"))
                relation = "negation" if kind == "prohibition" else "equivalence" if kind == "definition" else "constraint"
                edges.add((item.id, symbol, relation, item.id))
        for identifier in rule.evidence:
            edges.add((identifier, item.id, "priority", identifier))
    for finding in findings:
        if finding.classification is not Status.PROVEN:
            continue
        nodes[finding.id] = GraphNode(id=finding.id, label=finding.id, kind="conflict",
                                      instruction_ids=finding.instruction_ids)
        for identifier in finding.instruction_ids:
            nodes.setdefault(identifier, GraphNode(id=identifier, label=identifier, kind="instruction",
                                                   instruction_ids=(identifier,)))
            edges.add((identifier, finding.id, "evidence", identifier))
    return LogicGraph(
        nodes=tuple(nodes[key] for key in sorted(nodes)),
        edges=tuple(GraphEdge(source=src, target=dst, relation=kind, instruction_id=identifier)
                    for src, dst, kind, identifier in sorted(edges) if src in nodes and dst in nodes),
    )

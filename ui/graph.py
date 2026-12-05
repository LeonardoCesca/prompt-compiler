from collections import defaultdict

import plotly.graph_objects as go
import streamlit as st

from prompt_compiler.reporting import FindingView, Report

_COLORS = {"conflict": "#FF6B6B", "prohibition": "#F4B860", "condition": "#72B7FF",
           "action": "#72B7FF", "predicate": "#72B7FF", "obligation": "#C6F65D"}


def _positions(nodes, edges):
    incoming = defaultdict(set)
    for edge in edges:
        if edge.relation != "evidence":
            incoming[edge.target].add(edge.source)
    pending = {node.id for node in nodes if node.kind != "conflict"}
    layers = {}
    depth = 0
    while pending:
        ready = sorted(set(pending) - {node for node in pending if incoming[node] & pending})
        if not ready:
            ready = [min(pending)]
        for identifier in ready:
            layers[identifier] = depth
        pending.difference_update(ready)
        depth += 1
    for node in nodes:
        if node.kind == "conflict":
            layers[node.id] = depth
    columns = defaultdict(list)
    for identifier, column in layers.items():
        columns[column].append(identifier)
    return {identifier: (column, (len(group) - 1) / 2 - index)
            for column, group in columns.items() for index, identifier in enumerate(sorted(group))}


def render_graph(report: Report, finding: FindingView | None, copy):
    st.header(copy["graph"], anchor="logic-explorer")
    graph = report.logic_graph
    if not graph.nodes:
        st.caption(copy["waiting"])
        return
    st.caption(copy["graph_help"])
    focus = {finding.id, *finding.instruction_ids} if finding else set()
    involved = focus | {edge.source for edge in graph.edges if edge.target in focus}
    involved.update(edge.target for edge in graph.edges if edge.source in focus)
    filtered = focus and st.toggle(copy["filter_graph"], key="graph-focus")
    candidates = [node for node in graph.nodes if not filtered or node.id in involved]
    view = sorted(candidates, key=lambda node: (node.id not in involved, node.id))[:48]
    if not view:
        return
    view_ids = {node.id for node in view}
    edges = [edge for edge in graph.edges if edge.source in view_ids and edge.target in view_ids]
    position = _positions(view, edges)
    figure = go.Figure()
    for emphasized in (False, True):
        xs, ys = [], []
        for edge in edges:
            active = bool(focus) and (edge.target in focus or edge.source in focus)
            if active == emphasized:
                x1, y1 = position[edge.source]
                x2, y2 = position[edge.target]
                xs.extend([x1, x2, None])
                ys.extend([y1, y2, None])
        figure.add_scatter(x=xs, y=ys, mode="lines", hoverinfo="skip",
                           line={"color": "#FF6B6B" if emphasized else "#465669", "width": 2.4 if emphasized else 1})
    for edge in edges[:60]:
        x1, y1 = position[edge.source]
        x2, y2 = position[edge.target]
        figure.add_annotation(x=x2, y=y2, ax=x1, ay=y1, xref="x", yref="y", axref="x", ayref="y",
                              text="", showarrow=True, arrowsize=0.9, arrowhead=2, arrowwidth=1,
                              standoff=8, arrowcolor="#FF6B6B" if edge.target in focus or edge.source in focus else "#465669")
    figure.add_scatter(
        x=[position[node.id][0] for node in view], y=[position[node.id][1] for node in view],
        text=[node.label for node in view], customdata=[node.id for node in view],
        hovertext=[node.kind for node in view], hovertemplate="%{text} · %{hovertext}<extra></extra>",
        mode="markers+text", textposition="top center",
        marker={"size": [19 if node.id in focus else 14 for node in view],
                "color": [_COLORS.get(node.kind, "#A2ACB9") for node in view],
                "symbol": ["diamond" if node.id.startswith("F") and node.kind == "conflict"
                           else "square" if node.instruction_ids else "circle" for node in view]},
    )
    figure.update_layout(
        height=310, dragmode="pan", showlegend=False, hovermode="closest",
        font={"family": "monospace", "size": 11, "color": "#F2F4F7"},
        margin={"l": 26, "r": 26, "t": 28, "b": 22}, paper_bgcolor="#12161C", plot_bgcolor="#12161C",
        xaxis={"visible": False}, yaxis={"visible": False},
    )
    if len(candidates) > len(view):
        st.caption(copy["graph_limited"])
    event = st.plotly_chart(
        figure, theme=None, key=f"graph-{report.metadata.input_hash[:12]}-{finding.id if finding else 'all'}-{bool(filtered)}",
        on_select="rerun", selection_mode="points", config={"scrollZoom": True, "displaylogo": False},
    )
    chosen = next((point.get("customdata") for point in event.selection.points if point.get("customdata")), None)
    nodes = {node.id: node for node in graph.nodes}
    if chosen not in nodes:
        chosen = finding.id if finding and finding.id in nodes else view[0].id
    selected = st.selectbox(copy["node"], list(nodes), index=list(nodes).index(chosen),
                            format_func=lambda identifier: f"{nodes[identifier].label} · {nodes[identifier].kind}",
                            key=f"node-{report.metadata.input_hash[:8]}-{chosen}", filter_mode=None)
    nearby = [edge for edge in graph.edges if selected in {edge.source, edge.target}]
    ids = set(nodes[selected].instruction_ids) | {edge.instruction_id for edge in nearby if edge.instruction_id}
    with st.expander(copy["edges"]):
        st.text("\n".join(f"{nodes[edge.source].label} → {nodes[edge.target].label} · {edge.relation}"
                          for edge in nearby))
        for item in report.instructions:
            if item.id in ids:
                st.caption(f"{item.id} · {copy['line'].format(line=item.source.line, column=item.source.column)}")
                st.code(item.source.text, language=None, wrap_lines=True)

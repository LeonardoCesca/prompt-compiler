import json
from dataclasses import asdict
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from prompt_compiler.engine import describe
from prompt_compiler.models import Status
from prompt_compiler.repair import propose_repair
from prompt_compiler.reporting import ENGINE_VERSION, GRAMMAR_HASH, RULES_VERSION, Report
from prompt_compiler.scenario import inspect_scenario
from prompt_compiler.syntax import GRAMMAR_VERSION

ROOT = Path(__file__).resolve().parents[1]
GITHUB = "https://github.com/LeonardoCesca/prompt-compiler"


def _evidence(span, copy):
    st.caption(copy["line"].format(line=span.line, column=span.column))
    st.code(span.text, language=None, wrap_lines=True)


def findings_panel(report, copy, locale):
    metrics = st.columns(2)
    summary = report.summary
    metrics[0].metric(copy["proven"], summary.proven_conflicts)
    metrics[1].metric(copy["suspected"], summary.suspected_findings)
    metrics[0].metric(copy["unknown"], summary.unknown_instructions)
    formal = summary.formalized_instructions
    metrics[1].metric(copy["coverage"], f"{formal}/{summary.total_instructions}")
    if not report.findings:
        st.caption(copy["none"])
        return None
    labels = {finding.id: f"{finding.id} · {finding.classification} · {copy[finding.category.lower()]}"
              for finding in report.findings}
    selected = st.selectbox(copy["selected"], list(labels), format_func=labels.get,
                            key=f"finding-{report.metadata.input_hash[:12]}", filter_mode=None)
    finding = next(finding for finding in report.findings if finding.id == selected)
    explanation, _, _ = describe(finding.category.lower(), locale)
    st.write(explanation)
    for source in finding.evidence[:2]:
        _evidence(source, copy)
    if len(finding.evidence) > 2:
        st.markdown(f"[{copy['proof']} · {len(finding.evidence)} ↗](#proof-inspector)")
    return finding


def _verified_repair(report, finding, prompt, copy):
    if finding.classification != Status.PROVEN or finding.category not in {"CONTRADICTION", "CONDITIONAL_CONFLICT"}:
        return
    identity = report.metadata.input_hash, finding.id
    if st.button(copy["verify_repair"], key="verify-repair"):
        with st.spinner(copy["verify_repair"]):
            st.session_state["verified_repair"] = identity, propose_repair(prompt, report, finding.id)
    stored = st.session_state.get("verified_repair")
    if not stored or stored[0] != identity:
        return
    repair = stored[1]
    if repair.status == "VERIFIED":
        st.success(copy["repair_verified"].format(preserved=repair.preserved_instructions))
        st.code(repair.corrected, language=None, wrap_lines=True)
    else:
        st.info(copy["repair_abstained"])


def proof_panel(report, finding, copy, locale, prompt):
    st.header(copy["proof"], anchor="proof-inspector")
    if finding is None:
        checks = [check for scope in report.scopes for check in scope.checks]
        if checks:
            with st.expander(copy["model"]):
                for check in checks:
                    st.json(asdict(check), expanded=False)
        else:
            st.caption(copy["waiting"])
        return
    tabs = st.tabs([copy["simple"], copy["math"], copy["raw"]])
    explanation, recommendation, alternatives = describe(finding.category.lower(), locale)
    with tabs[0]:
        st.write(explanation)
        for span in finding.evidence:
            _evidence(span, copy)
        st.markdown(f"**{copy['recommendation']}**")
        for advice in alternatives or (recommendation,):
            st.code(advice, language=None, wrap_lines=True)
        st.caption(copy["tradeoff"])
        _verified_repair(report, finding, prompt, copy)
    proof = finding.verification
    with tabs[1]:
        if proof:
            st.text(f"{proof.method.upper()} · {proof.result}")
            if proof.reason:
                st.text(proof.reason)
            if proof.context_witness is not None:
                st.caption(copy["context"])
                st.code(json.dumps(proof.context_witness, ensure_ascii=False, indent=2), language="json")
            if proof.decision_model is not None:
                st.caption(copy["model"])
                st.code(json.dumps(proof.decision_model, ensure_ascii=False, indent=2), language="json")
            for line in proof.constraints:
                st.code(f"{line.instruction_id}   {line.expression}\n{line.smt}", language=None, wrap_lines=True)
            if proof.assumptions:
                st.caption(copy["premises"])
                st.code("\n".join(proof.assumptions), language=None, wrap_lines=True)
            if proof.unsat_core:
                st.text(f"{copy['core']} · {', '.join(proof.unsat_core)}")
        else:
            st.caption(explanation)
    with tabs[2]:
        st.json({
            "finding": finding.model_dump(mode="json"),
            "instructions": [item.model_dump(mode="json") for item in report.instructions
                             if item.id in finding.instruction_ids],
        }, expanded=False)


def scenario_panel(report, copy):
    scopes = {scope.name: [symbol for symbol in scope.symbols if symbol.role == "context"] for scope in report.scopes}
    available = [name for name, symbols in scopes.items() if symbols]
    with st.expander(copy["scenario"]):
        if not available:
            st.caption(copy["scenario_none"])
            return
        st.caption(copy["scenario_help"])
        prefix = report.metadata.input_hash[:10]
        scope = st.selectbox(copy["scope"], available, key=f"scenario-scope-{prefix}", filter_mode=None)
        with st.form(f"scenario-{scope}-{prefix}"):
            assignments = {}
            for variable in scopes[scope]:
                label = f"{variable.name} · {variable.sort}"
                if variable.sort == "boolean":
                    selected = st.radio(
                        label, ("unset", "true", "false"), horizontal=True,
                        format_func=lambda value: "—" if value == "unset" else value,
                    )
                    choice = None if selected == "unset" else selected == "true"
                else:
                    choice = st.text_input(label, max_chars=24)
                if choice is not None and choice != "":
                    assignments[variable.name] = choice
            submitted = st.form_submit_button(copy["run_scenario"])
        if submitted:
            try:
                values = {symbol.name: int(assignments[symbol.name]) if symbol.sort == "integer"
                          else assignments[symbol.name] for symbol in scopes[scope] if symbol.name in assignments}
                st.session_state["scenario_result"] = (prefix, scope, inspect_scenario(report, scope, values))
            except ValueError:
                st.session_state.pop("scenario_result", None)
                st.warning(copy["scenario_error"])
        stored = st.session_state.get("scenario_result")
        if stored and stored[:2] == (prefix, scope):
            scenario = stored[2]
            st.text(scenario.status)
            if scenario.core:
                st.caption(f"{copy['core']} · {', '.join(scenario.core)}")
            if scenario.model:
                st.json(scenario.model, expanded=False)
            if scenario.activations:
                st.table([asdict(activation) for activation in scenario.activations])


def coverage_panel(report, copy, locale):
    with st.expander(copy["coverage_inspector"]):
        members = [
            (copy["formalized"], sum(item.interpretation == "FORMALIZED" for item in report.instructions)),
            (copy["partial"], report.summary.partially_interpreted),
            (copy["unknown"], sum(item.interpretation == "UNKNOWN" for item in report.instructions)),
            (copy["excluded"], len(report.excluded)),
        ]
        figure = go.Figure(go.Bar(
            x=[value for _, value in members], y=[name for name, _ in members], orientation="h",
            marker_color=["#C6F65D", "#F4B860", "#72B7FF", "#A2ACB9"],
        ))
        figure.update_layout(height=205, margin={"l": 0, "r": 6, "t": 6, "b": 20},
                             showlegend=False, xaxis={"dtick": 1})
        st.plotly_chart(figure, config={"displayModeBar": False})
        st.caption(" · ".join(f"{name}: {value}" for name, value in members))
        for item in report.instructions:
            reason = copy[item.reason] if item.reason else copy["formalized"]
            st.caption(f"{item.id} · {reason}")
            _evidence(item.source, copy)
            if item.reason:
                st.write(describe(item.reason, locale)[0])
        for block in report.excluded:
            st.caption(copy["example_reason" if block.reason == "example" else block.reason])
            _evidence(block.source, copy)


def _signature(finding):
    lines = finding.verification.constraints if finding.verification else ()
    evidence = tuple(sorted(line.expression for line in lines)) if lines else tuple(
        " ".join(span.text.casefold().split()) for span in finding.evidence
    )
    return finding.category, evidence


def compare_reports(previous, current):
    old = {_signature(item): item for item in previous.findings if item.classification is not Status.UNKNOWN}
    new = {_signature(item): item for item in current.findings if item.classification is not Status.UNKNOWN}
    incomplete = (current.coverage or 0) < (previous.coverage or 0)
    incomplete |= current.summary.formalized_instructions < previous.summary.formalized_instructions
    incomplete |= any(item.id in current.unknown_instructions and item.interpretation == "FORMALIZED"
                      for item in previous.instructions)
    incomplete |= current.summary.verification_status in {"UNKNOWN", "PARTIAL"}
    return tuple(old[key] for key in sorted(old.keys() - new.keys())), tuple(
        new[key] for key in sorted(new.keys() - old.keys())
    ), incomplete


def comparison_panel(previous, report, copy):
    with st.expander(copy["compare"]):
        if previous is None:
            st.caption(copy["compare_empty"])
            return
        removed, introduced, incomplete = compare_reports(previous, report)
        st.table([
            {"": copy["prior"], copy["coverage"]: f"{previous.coverage or 0:.0%}",
             copy["unknown"]: previous.summary.unknown_instructions},
            {"": copy["current"], copy["coverage"]: f"{report.coverage or 0:.0%}",
             copy["unknown"]: report.summary.unknown_instructions},
        ])
        st.write(f"{copy['removed' if incomplete else 'resolved']} · {len(removed)}")
        for item in removed:
            st.text(f"{item.classification} · {copy[item.category.lower()]}")
        st.write(f"{copy['new']} · {len(introduced)}")
        for item in introduced:
            st.text(f"{item.classification} · {copy[item.category.lower()]}")
        if incomplete:
            st.warning(copy["coverage_drop"])


def shareable(report: Report, copy, locale: str, markdown: bool):
    lines = [("# " if markdown else "") + "Prompt Compiler", f"v{ENGINE_VERSION}", "",
             f"{copy['coverage']}  {report.coverage or 0:.1%}",
             f"{copy['proven']}  {report.summary.proven_conflicts}",
             f"{copy['suspected']}  {report.summary.suspected_findings}",
             f"{copy['unknown']}  {report.summary.unknown_instructions}", ""]
    for finding in report.findings:
        explanation, recommendation, _ = describe(finding.category.lower(), locale)
        title = f"{finding.id} · {finding.classification} · {copy[finding.category.lower()]}"
        lines.extend([("## " if markdown else "") + title,
                      f"{', '.join(finding.instruction_ids)} · {explanation}", recommendation, ""])
    lines.extend([copy["reliability_limits"], "", "Developed by Leonardo Cesca."])
    return "\n".join(lines)


def export_panel(report, copy, locale):
    with st.expander(copy["downloads"]):
        st.caption(copy["download_detail"])
        buttons = [
            ("download_json", report.to_json(), "json", "application/json"),
            ("download_md", shareable(report, copy, locale, True), "md", "text/markdown"),
            ("download_text", shareable(report, copy, locale, False), "txt", "text/plain"),
        ]
        for column, (label, payload, ext, mime) in zip(st.columns(3), buttons, strict=True):
            column.download_button(copy[label], payload, f"prompt-compiler-report.{ext}", mime, on_click="ignore")


def reliability_panel(copy):
    st.header(copy["reliability"], anchor="engine-reliability")
    st.caption(f"Engine {ENGINE_VERSION} · Grammar {GRAMMAR_VERSION} · Rules {RULES_VERSION}")
    directory = ROOT / "benchmarks"
    report_path = directory / "reliability" / "results.json"
    try:
        hardening = json.loads(report_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        hardening = {}
    if hardening.get("engine_version") == ENGINE_VERSION and hardening.get("grammar_hash") == GRAMMAR_HASH:
        st.caption(f"{copy['quality_gate']} · {hardening['quality_gate']['classification']}")
        choice = st.selectbox(copy["evaluation_corpus"], ("independent", "public", "historical"),
                              format_func=lambda name: copy[f"corpus_{name}"], key="evaluation-corpus", filter_mode=None)
        results = hardening["prompts"][choice]
    else:
        file = directory / "published.json"
        results = json.loads(file.read_text(encoding="utf-8"))["holdout"] if file.is_file() else None
    if results:
        display = []
        for name, entry in results["groups"].items():
            point = entry["prompt_level"]
            display.append({
                copy["scope"]: name.upper(), "N": entry["prompts"],
                "Precision": _percentage(point["precision"]), "Recall": _percentage(point["recall"]),
                "F1": _percentage(point["f1_score"]), "FPR": _percentage(point["false_positive_rate"]),
                "FNR": _percentage(point["false_negative_rate"]),
                "TP / FP / TN / FN": " / ".join(str(point[key]) for key in ("tp", "fp", "tn", "fn")),
                copy["coverage"]: f"{_percentage(entry['formal_coverage'])} "
                                  f"({entry['formal_instructions']}/{entry['total_instructions']})",
                "Unknown": _percentage(entry["unknown_rate"]), "Stability": _percentage(entry["stability_rate"]),
                "p50 (ms)": entry["latency_ms"]["p50"], "p95 (ms)": entry["latency_ms"]["p95"],
            })
        st.dataframe(display, hide_index=True)
        with st.expander(copy["detectors"]):
            rows = []
            for field, label in (("linguistic_micro", "linguistic"), ("verification_micro", "verification")):
                for name, entry in results["groups"].items():
                    point = entry[field]
                    rows.append({
                        "": copy[label], copy["scope"]: name.upper(), "Precision": _percentage(point["precision"]),
                        "Recall": _percentage(point["recall"]), "F1": _percentage(point["f1_score"]),
                        "TP / FP / TN / FN": " / ".join(str(point[key]) for key in ("tp", "fp", "tn", "fn")),
                    })
            st.dataframe(rows, hide_index=True)
    st.caption(copy["reliability_basis"])
    st.write(copy["reliability_limits"])
    st.markdown(f"[Benchmark ↗]({GITHUB}/tree/master/benchmarks) · [Tests ↗]({GITHUB}/tree/master/tests)")


def _percentage(value):
    return "—" if value is None else f"{value:.1%}"

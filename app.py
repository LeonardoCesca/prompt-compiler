import json
from hashlib import sha256
from html import escape
from pathlib import Path

import streamlit as st

from prompt_compiler.engine import (
    MAX_CLAUSES,
    MAX_PROMPT_LENGTH,
    PromptEncodingError,
    PromptLimitError,
    analyze,
)
from ui.examples import EXAMPLES
from ui.graph import render_graph
from ui.workbench import (
    GITHUB,
    comparison_panel,
    coverage_panel,
    export_panel,
    findings_panel,
    proof_panel,
    reliability_panel,
    scenario_panel,
)

_UI = Path(__file__).with_name("ui")
_COPY = {locale: json.loads((_UI / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
         for locale in ("en", "pt")}
_LANGUAGES = {"en": "EN · English", "pt": "PT · Português"}
# Terminal icon from the ISC-licensed Lucide icon set.
_TERMINAL = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/></svg>'
)


def _set_draft(value):
    st.session_state["draft"] = value
    st.session_state["native_prompt"] = value
    st.session_state.pop("verified_repair", None)


def _example():
    key = st.session_state["example"]
    if key:
        example = EXAMPLES[key]
        _set_draft(example.prompt)
        st.session_state["grammar"] = example.language


def _native_dirty():
    st.session_state["draft"] = st.session_state["native_prompt"]
    st.session_state.pop("verified_repair", None)


def _clear():
    for key in ("report", "previous", "timeline", "scenario_result"):
        st.session_state.pop(key, None)
    _set_draft("")


def _editor(copy, finding):
    draft = st.session_state.get("draft", "")
    plain = st.toggle(copy["native"], key="native")
    st.session_state.setdefault("native_prompt", draft)
    with st.container(key="pc_prompt_workspace"):
        prompt = st.text_area(copy["prompt"], height=258, placeholder=copy["placeholder"], max_chars=MAX_PROMPT_LENGTH,
                              on_change=_native_dirty, key="native_prompt")
        if not plain:
            lines = sorted({line for span in finding.evidence
                            for line in range(span.line, span.line + span.text.count("\n") + 1)}) if finding else []
            line_data = ",".join(map(str, lines))
            st.html(
                f'<div data-pc-editor data-lines="{line_data}" data-limit="{MAX_PROMPT_LENGTH}" '
                f'data-chars="{escape(copy["chars"])}" data-copied="{escape(copy["copied"])}" '
                f'data-copy-failed="{escape(copy["copy_failed"])}">'
                f'<button class="pc-copy" type="button">{escape(copy["copy"])}</button>'
                '<span class="pc-count" aria-live="off"></span></div>'
                "<script>" + (_UI / "editor.js").read_text(encoding="utf-8") + "</script>",
                unsafe_allow_javascript=True,
            )
        else:
            st.caption(f"{len(prompt):,} / {MAX_PROMPT_LENGTH:,} {copy['chars']}")
            if prompt:
                with st.expander(copy["copy"]):
                    st.code(prompt, language=None, line_numbers=True, wrap_lines=True)
    controls = st.columns([2, 1])
    compiled = controls[0].button(copy["compile"], type="primary", key="compile-native")
    controls[1].button(copy["clear"], on_click=_clear, key="clear-native")
    return prompt if compiled else None


def _compile(prompt, language, copy, locale):
    if not prompt.strip():
        st.warning(copy["empty"])
        return
    timeline = []
    with st.status(copy["timeline"], expanded=True) as status:
        def advance(stage, state):
            timeline.append((stage, state))
            st.text(f"{copy[stage]} · {copy['partial_stage' if state == 'partial' else 'complete']}")

        try:
            report = analyze(prompt, language, locale=locale, progress=advance)
        except PromptEncodingError:
            status.update(state="error")
            st.warning(copy["encoding"])
            return
        except PromptLimitError:
            status.update(state="error")
            st.warning(copy["limit"].format(chars=MAX_PROMPT_LENGTH, clauses=MAX_CLAUSES))
            return
        status.update(state="complete")
    prior = st.session_state.get("report")
    if prior and prior.metadata.input_hash != report.metadata.input_hash:
        st.session_state["previous"] = prior
    st.session_state["report"] = report
    st.session_state["timeline"] = timeline
    st.session_state["draft"] = prompt
    st.session_state.pop("scenario_result", None)
    st.session_state.pop("verified_repair", None)
    st.rerun()


def main():
    st.set_page_config(page_title="Prompt Compiler", layout="wide")
    st.html("<style>" + (_UI / "workbench.css").read_text(encoding="utf-8") + "</style>")
    selectboxes = (_UI / "selectboxes.js").read_text(encoding="utf-8")
    with st.container(key="pc_header"):
        brand, language_switch, github = st.columns([5, 1.7, 1], vertical_alignment="center")
        brand.html(f'<div class="pc-brand">{_TERMINAL}<span>PROMPT.COMPILER</span></div><script>{selectboxes}</script>',
                   unsafe_allow_javascript=True)
        locale = language_switch.selectbox("Interface", list(_LANGUAGES), format_func=_LANGUAGES.get,
                                           key="locale", filter_mode=None)
        github.html(f'<a class="pc-github" href="{GITHUB}">GitHub ↗</a>')
    copy = _COPY[locale]
    st.html(f'<div class="pc-hero"><h1>Good prompts are engineered.</h1>'
            f'<p>{copy["value"]}</p><p class="pc-subtitle">{copy["subtitle"]}</p></div>')
    report = st.session_state.get("report")
    workspace, diagnostics = st.columns([1.6, 1], gap="large")
    with diagnostics:
        st.header(copy["diagnostics"])
        if report is not None:
            finding = findings_panel(report, copy, locale)
        else:
            finding = None
            st.caption(copy["waiting"])
    with workspace:
        st.header(copy["workspace"])
        gallery, selector = st.columns([1.25, 1])
        gallery.selectbox(copy["example"], list(EXAMPLES), index=None, placeholder=copy["choose_example"],
                          format_func=lambda key: f"{EXAMPLES[key].title} ({EXAMPLES[key].language.upper()})",
                          on_change=_example, key="example", filter_mode=None)
        grammars = {"auto": copy["auto"], **_LANGUAGES}
        language = selector.selectbox(copy["grammar"], list(grammars), format_func=grammars.get,
                                      key="grammar", filter_mode=None)
        submitted = _editor(copy, finding)
        if submitted is not None:
            _compile(submitted, language, copy, locale)
        if report is not None:
            draft_hash = sha256(st.session_state.get("draft", "").encode("utf-8", errors="surrogatepass")).hexdigest()
            if draft_hash != report.metadata.input_hash or language != report.metadata.language:
                st.caption("Resultado da última compilação." if locale == "pt" else "Showing the last compilation.")
            with st.expander(copy["timeline"]):
                for index, (stage, state) in enumerate(st.session_state["timeline"], 1):
                    st.text(f"{index:02}  {copy[stage]} · {copy['partial_stage' if state == 'partial' else 'complete']}")
                if any(item.verification and item.verification.reason == "timeout" for item in report.findings):
                    st.warning(copy["timed_out"])
        st.caption(copy["privacy"])
    if report is not None:
        st.divider()
        render_graph(report, finding, copy)
        st.divider()
        proof, tools = st.columns([1.6, 1], gap="large")
        with proof:
            proof_panel(report, finding, copy, locale, st.session_state.get("draft", ""))
        with tools:
            scenario_panel(report, copy)
            coverage_panel(report, copy, locale)
            comparison_panel(st.session_state.get("previous"), report, copy)
            export_panel(report, copy, locale)
    st.divider()
    reliability_panel(copy)
    st.divider()
    st.caption("Developed by Leonardo Cesca.")


if __name__ == "__main__":
    main()

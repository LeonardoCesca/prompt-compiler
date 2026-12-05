import streamlit as st

from prompt_compiler.engine import MAX_CLAUSES, MAX_PROMPT_LENGTH, PromptLimitError, Report, analyze
from prompt_compiler.models import Finding, Status
from prompt_compiler.presentation import ATTRIBUTES, COPY, EXAMPLES


def _clear_report():
    st.session_state.pop("report", None)


def _load_example():
    example = st.session_state["example"]
    if example is not None:
        st.session_state["prompt"] = EXAMPLES[example]
        _clear_report()


def _finding(finding: Finding, copy: dict[str, str], language: str):
    st.write(finding.explanation)
    for index, span in enumerate(finding.spans, start=1):
        if len(finding.spans) > 1:
            st.caption(f"{copy['clause']} {index}")
        st.code(span.text, language=None, wrap_lines=True)
    st.markdown(f"**{copy['suggestion']}**")
    st.write(finding.suggestion)
    witness = finding.counterexample
    if witness is None:
        return
    if witness.input_words is not None:
        st.write(copy["input_witness"].format(words=witness.input_words))
    if witness.output_examples:
        st.caption(copy["output_witness"])
        attribute = ATTRIBUTES[language].get(witness.attribute, witness.attribute)
        for example in witness.output_examples:
            number = finding.spans.index(example.violates) + 1
            value = example.value
            if isinstance(value, bool):
                value = copy["yes"] if value else copy["no"]
            st.text(f"{attribute} = {value} → {copy['clause']} {number}")


def _report(report: Report, copy: dict[str, str]):
    title, export = st.columns([3, 1], vertical_alignment="center")
    title.header(copy["diagnosis"])
    export.download_button(
        copy["download"], report.to_json(), file_name="prompt-compiler-report.json",
        mime="application/json", on_click="ignore", width="stretch",
    )
    score = f"{report.quality_score}/100" if report.quality_score is not None else "—"
    coverage = f"{report.coverage:.0%}" if report.coverage is not None else "—"
    columns = st.columns(4)
    for column, key, value in zip(
        columns,
        ("score", "coverage", "ambiguities", "contradictions"),
        (score, coverage, report.ambiguities, report.contradictions),
        strict=True,
    ):
        column.metric(copy[key], value, border=True)
    st.caption(copy["metrics"].format(parsed=len(report.formal_instructions), total=report.clause_count))
    if not report.clause_count:
        st.info(copy["no_clauses"])
    elif not report.findings:
        st.success(copy["none_found"])
    substantive = [finding for finding in report.findings if finding.status is not Status.UNKNOWN]
    unknown = [finding for finding in report.findings if finding.status is Status.UNKNOWN]
    for index, finding in enumerate(substantive):
        with st.expander(f"{finding.status.value} · {copy[finding.code]}", expanded=index == 0):
            _finding(finding, copy, report.language)
    if unknown:
        with st.expander(f"UNKNOWN · {copy['unknown']} ({len(unknown)})"):
            # Group repeated coverage warnings under one explanation.
            for code in ("unsupported_clause", "verification_incomplete"):
                matching = [finding for finding in unknown if finding.code == code]
                if matching:
                    st.markdown(f"**{copy[code]}**")
                    st.write(matching[0].explanation)
                    for finding in matching:
                        for span in finding.spans:
                            st.code(span.text, language=None, wrap_lines=True)
                    st.markdown(f"**{copy['suggestion']}**")
                    st.write(matching[0].suggestion)


def main():
    st.set_page_config(page_title="Prompt Compiler", layout="wide")
    st.html(
        "<style>.stMainBlockContainer { max-width: 70rem; padding-top: 2.5rem; }"
        "[data-testid='stTextArea'] textarea { font-family: ui-monospace, monospace; }</style>"
    )
    title, controls = st.columns([4, 1], vertical_alignment="center")
    title.title("Prompt Compiler")
    language = controls.selectbox(
        "Language / Idioma", ["en", "pt"], format_func={"en": "English", "pt": "Português"}.get,
        on_change=_clear_report, key="language",
    )
    copy = COPY[language]
    st.write(copy["intro"])
    with st.container(border=True):
        st.selectbox(
            copy["examples"], list(EXAMPLES), index=None, placeholder=copy["select"],
            on_change=_load_example, key="example",
        )
        prompt = st.text_area(
            copy["prompt"], placeholder=copy["placeholder"], height=230,
            max_chars=MAX_PROMPT_LENGTH, on_change=_clear_report, key="prompt",
        )
        if st.button(copy["analyze"], type="primary", key="analyze"):
            _clear_report()
            if not prompt.strip():
                st.warning(copy["empty"])
            else:
                try:
                    st.session_state["report"] = analyze(prompt, language)
                except PromptLimitError:
                    st.warning(copy["limit"].format(chars=MAX_PROMPT_LENGTH, clauses=MAX_CLAUSES))
    if "report" in st.session_state:
        _report(st.session_state["report"], copy)
    st.divider()
    st.caption("Developed by Leonardo Cesca.")


if __name__ == "__main__":
    main()

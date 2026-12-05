from pathlib import Path

import pytest
from streamlit.proto.SelectWidgetFilterMode_pb2 import FILTER_MODE_NONE
from streamlit.testing.v1 import AppTest

from prompt_compiler.engine import analyze
from ui.examples import EXAMPLES
from ui.workbench import compare_reports, shareable

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_example_compilation_and_exports():
    app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    assert not app.exception
    app.selectbox(key="example").select("transitive-en").run()
    assert "If C, do not execute D." in app.text_area(key="native_prompt").value
    app.button(key="compile-native").click().run()
    assert not app.exception
    assert all(select.proto.filter_mode == FILTER_MODE_NONE for select in app.selectbox)
    assert {metric.label: metric.value for metric in app.metric} == {
        "Proven conflicts": "1", "Unknown instructions": "0", "Suspected issues": "0", "Formal coverage": "4/4",
    }
    assert {button.proto.label for button in app.get("download_button")} == {
        "Download JSON", "Download Markdown", "Download text",
    }
    app.button(key="clear-native").click().run()
    assert app.text_area(key="native_prompt").value == ""
    assert not app.metric


def test_interface_and_prompt_language_are_independent():
    app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    app.selectbox(key="locale").select("pt").run()
    assert app.button(key="compile-native").label == "Compilar prompt"
    app.button(key="compile-native").click().run()
    assert app.warning[0].value == "Insira um prompt para compilar."
    app.selectbox(key="example").select("numeric-en").run()
    assert app.selectbox(key="grammar").value == "en"
    app.button(key="compile-native").click().run()
    assert not app.exception
    assert app.metric[0].label == "Conflitos comprovados"
    assert app.metric[0].value == "1"


def test_scenario_form_uses_the_selected_context():
    app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    app.selectbox(key="example").select("transitive-en").run()
    app.button(key="compile-native").click().run()
    field = next(radio for radio in app.radio if radio.label == "a · boolean")
    field.set_value("true")
    next(button for button in app.button if button.label == "Verify context").click().run()
    assert any(element.value == "UNSAT" for element in app.text)


def test_verified_correction_keeps_the_current_editor_text():
    app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    prompt = "Use at least 21 words. Use at most 17 words. Include links."
    app.text_area(key="native_prompt").set_value(prompt)
    app.button(key="compile-native").click().run()
    app.button(key="verify-repair").click().run()
    assert not app.exception
    assert app.text_area(key="native_prompt").value == prompt
    stored = app.session_state["verified_repair"][1]
    assert stored.status == "VERIFIED"
    assert stored.corrected and not analyze(stored.corrected).findings


@pytest.mark.parametrize("example", list(EXAMPLES.values()), ids=lambda example: example.title)
def test_gallery_golden_categories(example):
    report = analyze(example.prompt, example.language)
    assert tuple(item.category for item in report.findings) == example.expected


def test_shareable_export_does_not_leak_source_and_coverage_loss_is_explicit():
    from app import _COPY

    old = analyze("Use 5 words. Use 10 words. Redact the name QUUX_PRIVATE.")
    report = analyze("Use 5 words. Write any length you wish.")
    missing, new, degraded = compare_reports(old, report)
    assert len(missing) == 1
    assert not new and degraded
    for markdown in (True, False):
        payload = shareable(old, _COPY["en"], "en", markdown)
        assert "QUUX_PRIVATE" not in payload
        assert "Use 5 words." not in payload

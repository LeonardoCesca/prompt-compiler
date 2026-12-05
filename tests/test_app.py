from pathlib import Path

from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_example_analysis_and_download_control():
    app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    assert not app.exception
    assert not app.metric
    app.selectbox(key="example").select("Conditional conflict (EN)").run()
    assert "more than 100 words" in app.text_area(key="prompt").value
    app.button(key="analyze").click().run()
    assert not app.exception
    assert {metric.label: metric.value for metric in app.metric} == {
        "Prompt Quality Score": "75/100",
        "Formal Coverage": "100%",
        "Ambiguities": "0",
        "Proven Contradictions": "1",
    }
    assert app.expander[0].label.startswith("PROVEN")
    assert app.get("download_button")[0].proto.label == "Download JSON"
    assert any("101 words" in block.value for block in app.markdown)
    app.text_area(key="prompt").set_value("Use 4 words.").run()
    assert not app.metric


def test_portuguese_analysis_and_empty_prompt():
    app = AppTest.from_file(str(APP_PATH), default_timeout=30).run()
    app.selectbox(key="language").select("pt").run()
    assert app.button(key="analyze").label == "Analisar prompt"
    app.button(key="analyze").click().run()
    assert app.warning[0].value == "Digite um prompt para analisar."
    app.text_area(key="prompt").set_value("Seja breve. Use no máximo 30 palavras.")
    app.button(key="analyze").click().run()
    assert not app.exception
    assert app.metric[2].value == "1"
    assert app.expander[0].label == "SUSPECTED · Expressão vaga"
    assert app.expander[1].label.startswith("UNKNOWN")

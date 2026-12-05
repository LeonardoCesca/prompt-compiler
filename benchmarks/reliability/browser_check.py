"""Exercise verified repairs through Streamlit using an optional Playwright install."""

import argparse
import json
from pathlib import Path


def main():
    from playwright.sync_api import expect, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8501/")
    parser.add_argument("--browser-path", type=Path)
    args = parser.parse_args()
    original = "Use at least 21 words.\nUse at most 17 words.\nInclude links."
    candidate = "Use at least 21 words.\nUse at most 21 words.\nInclude links."

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.browser_path)
        desktop = browser.new_context(viewport={"width": 1440, "height": 1080})
        page = desktop.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.url)
        editor = page.get_by_role("textbox", name="Prompt", exact=True)
        expect(editor).to_be_visible(timeout=45_000)
        examples = page.get_by_role("combobox", name="Examples", exact=True)
        expect(examples).to_have_attribute("readonly", "")
        examples.click()
        expect(page.get_by_role("option").first).to_be_visible()
        page.keyboard.type("arbitrary text")
        page.keyboard.insert_text("pasted text")
        expect(examples).to_have_value("")
        examples.press("Escape")

        editor.fill(original)
        compile_button = page.get_by_role("button", name="Compile Prompt")
        compile_button.click()
        page.get_by_role("button", name="Verify a correction").click(timeout=30_000)
        expect(page.get_by_text("Verified in all modeled contexts.", exact=False)).to_be_visible(timeout=30_000)
        result = page.locator("code").filter(has_text="Use at most 21 words.").last
        expect(result).to_be_visible()
        assert result.inner_text() == candidate
        expect(editor).to_have_value(original)

        editor.fill(result.inner_text())
        compile_button.click()
        expect(page.get_by_text("The analysis reported no findings.")).to_be_visible(timeout=30_000)
        page.get_by_text("Before & After", exact=True).click()
        expect(page.get_by_text("Findings resolved within retained coverage · 1")).to_be_visible()
        page.get_by_text("Export report", exact=True).click()
        with page.expect_download() as downloaded:
            page.get_by_role("button", name="Download JSON").click()
        payload = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
        assert payload["summary"]["proven_conflicts"] == payload["summary"]["unknown_instructions"] == 0
        assert payload["summary"]["formalized_instructions"] == 3
        assert not errors, errors

        phone = browser.new_page(viewport={"width": 390, "height": 840})
        phone.goto(args.url)
        mobile_editor = phone.get_by_role("textbox", name="Prompt", exact=True)
        expect(mobile_editor).to_be_visible(timeout=45_000)
        expect(mobile_editor).to_have_value("")
        expect(phone.get_by_text("Verified in all modeled contexts.", exact=False)).to_have_count(0)
        browser.close()
    print("Desktop repair, unchanged editor, recompile, comparison, JSON export and isolated mobile session passed.")


if __name__ == "__main__":
    main()

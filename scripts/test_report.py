#!/usr/bin/env python3
"""Optional offline UI smoke test. Requires Python Playwright and local Chromium."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def verify(page, source, width, shots, failures):
    page.set_viewport_size({"width": width, "height": 960})
    page.set_content(source, wait_until="load")
    assert not failures, failures
    assert page.get_by_role("radio").count() == 6
    assert page.locator("#guards tr").count() == 8
    assert page.locator("#benchmarks tr").count() in (2, 4)
    assert page.locator("#checks").inner_text().startswith("44 / 44")
    assert page.locator("#save-patch").is_visible()
    assert not page.locator("#paired").is_visible() or page.locator("#raw-pairs tr").count() == 100
    if shots:
        page.screenshot(path=shots / f"overview-{width}.png")
    for label, key, patch in [
        ("Python · Recipe", "python-recipe", "python/correct.patch"),
        ("Python · Diff", "python-external", "python/agent.patch"),
        ("Clear all", "clear-all", "python/clear-all.patch"),
        ("JS · Recipe", "javascript-recipe", "javascript/correct.patch"),
        ("TS · Diff", "typescript-external", "typescript/correct.patch"),
        ("Python · Agent", "python-agent", "python/correct.patch"),
    ]:
        page.locator("label span").get_by_text(label, exact=True).click()
        expected = json.loads((ROOT / "evidence/acceptance" / (key+".json")).read_text())["receipt"]
        assert json.loads(page.locator("#json").text_content()) == expected
        assert page.locator("#verdict-text").inner_text().startswith("Rejected" if key == "clear-all" else "Passed")
        assert page.locator("#after line[marker-end]").count() == (0 if key == "clear-all" else 1)
        assert page.locator("#before line[marker-end]").count() == 2
        assert page.locator("#save-patch").is_visible() == (key != "clear-all")
        assert page.locator("#spans tr").count() == len(expected["trace"]["spans"])
        assert page.locator("#checks").inner_text().startswith(f"{expected['after']['passed']} / 44")
        text = (ROOT / "examples" / patch).read_text()
        assert page.locator("#lines span").all_text_contents() == text.splitlines()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Overflow at {width}"
        if shots and key == "clear-all":
            page.screenshot(path=shots / f"rejected-{width}.png")
        if width == 1280:
            with tempfile.TemporaryDirectory() as work:
                dest = Path(work) / "record"
                with page.expect_download() as result:
                    page.locator("#save-receipt").click()
                result.value.save_as(dest)
                assert json.loads(dest.read_bytes()) == expected
                if key != "clear-all":
                    with page.expect_download() as result:
                        page.locator("#save-patch").click()
                    result.value.save_as(dest)
                    assert dest.read_bytes() == text.encode()
    page.get_by_role("radio", name="Python · Agent").focus()
    page.keyboard.press("ArrowRight")
    assert page.get_by_role("radio", name="Python · Recipe").is_checked()
    assert page.locator("#spend").inner_text().endswith("0 calls")
    page.keyboard.press("ArrowLeft")
    for summary in page.locator("details summary").all():
        if summary.is_visible():
            summary.click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Expanded overflow at {width}"
    assert page.locator("#json").is_visible()
    if shots and width == 1280:
        page.screenshot(path=shots / "expanded.png", full_page=True)
    assert not failures, failures
    print(f"{width}px   6 attempts, safety cases, keyboard, disclosure and layout OK")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--html", type=Path, default=ROOT / "evidence/report.html")
    p.add_argument("--shots", type=Path)
    p.add_argument("--chromium", default=shutil.which("chromium"))
    args = p.parse_args()
    if args.shots:
        args.shots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, headless=True)
        try:
            context = browser.new_context(offline=True, service_workers="block", accept_downloads=True)
            issues = []
            context.on("request", lambda r: issues.append("Unexpected network request") if
                       not r.url.startswith(("data:", "blob:")) else None)
            for width in [1280, 768, 390, 320]:
                page = context.new_page()
                page.on("pageerror", lambda e: issues.append(str(e)))
                page.on("console", lambda msg: issues.append(msg.text) if msg.type == "error" else None)
                page.set_default_timeout(3000)
                verify(page, args.html.read_text(encoding="utf-8"), width, args.shots, issues)
                page.close()
            context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()

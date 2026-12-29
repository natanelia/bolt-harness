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
    assert page.get_by_role("radio").count() == 7
    assert page.locator("#guards tr").count() == 9
    assert page.locator("#benchmarks tr").count() in (3, 5)
    assert page.locator("#memory-rows tr").count() == 2
    assert page.locator("#checks").inner_text().startswith("44 / 44")
    assert page.locator("#save-patch").is_visible()
    if page.locator("#paired").is_visible():
        assert page.locator("#raw-pairs tr").count() == 100
        assert page.locator("#operation-summary tr").count() == 8
        assert page.locator("#guest-share").text_content()
    if shots:
        page.screenshot(path=shots / f"overview-{width}.png")
    for label, key, patch in [
        ("Python · Recipe", "python-recipe", "python/correct.patch"),
        ("Python · Diff", "python-external", "python/agent.patch"),
        ("Clear all", "clear-all", "python/clear-all.patch"),
        ("Keep B→B", "both-removed", "python/both-removed.patch"),
        ("JS · Recipe", "javascript-recipe", "javascript/correct.patch"),
        ("TS · Diff", "typescript-external", "typescript/correct.patch"),
        ("Python · Agent", "python-agent", "python/correct.patch"),
    ]:
        page.locator("label span").get_by_text(label, exact=True).click()
        expected = json.loads((ROOT / "evidence/acceptance" / (key+".json")).read_text())["receipt"]
        assert json.loads(page.locator("#json").text_content()) == expected
        passed = expected["status"] == "verified"
        assert page.locator("#verdict-text").inner_text().startswith("Passed" if passed else "Rejected")
        assert page.locator("#restore").is_disabled()
        assert page.locator("#filter-count").inner_text().endswith(f"{expected['after']['passed']} / 44 passed")
        assert page.locator("#after line[marker-end]").count() == (0 if key == "clear-all" else 1)
        assert page.locator("#before line[marker-end]").count() == 2
        assert page.locator("#save-patch").is_visible() == passed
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
                if passed:
                    with page.expect_download() as result:
                        page.locator("#save-patch").click()
                    result.value.save_as(dest)
                    assert dest.read_bytes() == text.encode()
    page.get_by_role("radio", name="Python · Agent").focus()
    page.keyboard.press("ArrowRight")
    assert page.get_by_role("radio", name="Python · Recipe").is_checked()
    assert page.locator("#spend").inner_text().endswith("0 calls")
    page.keyboard.press("ArrowLeft")
    # Check every recorded filter choice and the exact output at each step of each displayed counterexample.
    info = json.loads(page.locator("#report-data").text_content())["formal"]
    assert len(info["rows"]) == 48 and len(info["models"]) == 7
    assert info["controls"] == 25 and page.locator("#caught").inner_text() == "25 / 25"
    assert set(info["examples"]) == {"accept-prepared-on-restart", "accept-clear-all", "trust-saved-status",
                                     "skip-export-recheck", "succeed-without-output", "join-stalled-output",
                                     "detach-complete-output"}
    page.locator("#filters input").last.check()
    assert "Case 5" in page.locator("#filter-detail").inner_text()
    if shots and width in (390, 1280):
        page.locator(".explorer").screenshot(path=shots / f"explorer-{width}.png")
    if width == 1280:
        for record in info["rows"]:
            page.select_option("#language", record["language"])
            page.evaluate("""mask => {
                const inputs = document.querySelectorAll("#filters input");
                inputs.forEach(b=>b.checked = Boolean(Number(b.value)&mask));
                inputs[0].dispatchEvent(new Event("change"));
            }""", record["mask"])
            assert page.locator("#filter-count").inner_text().endswith(f"{record['passed']} / 44 passed")
            assert ("Case " in page.locator("#filter-detail").inner_text()) == (record["verdict"] == "failed")
    if page.locator("#restore").is_enabled():
        page.locator("#restore").click()
    assert page.locator("#filter-count").inner_text().endswith("44 / 44 passed")
    assert len(info["recovery"]) == page.locator("#recovery-rows tr").count() == 26
    for index, row in enumerate(info["recovery"]):
        values = page.locator("#recovery-rows tr").nth(index).locator("td").all_text_contents()
        assert values[1:3] == (["0", "0"] if row["fault"] == "intact" else ["6", "6"])
        assert values[-1] == {2: "Baseline", 5: "Candidate"}.get(row["identified"], "—")
    for name, example in info["examples"].items():
        page.select_option("#mutation", name)
        assert page.locator("#next-state").is_disabled()
        assert page.locator("#step-title").inner_text().endswith(example["invariant"])
        if name == "accept-prepared-on-restart":
            assert "7 records" in page.locator("#reader-note").inner_text() and "exit 6" in page.locator("#reader-note").inner_text()
        else:
            assert not page.locator("#reader-note").is_visible()
        if shots and name == "accept-prepared-on-restart" and width in (390, 1280):
            page.locator(".models").screenshot(path=shots / f"model-{width}.png")
        page.locator("#prev-state").click()
        assert json.loads(page.locator("#model-json").text_content()) == example["states"][-2]
        page.locator("#counter-position").press("Home")
        assert page.locator("#prev-state").is_disabled()
        assert json.loads(page.locator("#model-json").text_content()) == example["states"][0]
        if width == 1280:
            for expected_state in example["states"][1:]:
                page.locator("#counter-position").press("ArrowRight")
                assert json.loads(page.locator("#model-json").text_content()) == expected_state
                if name == "accept-prepared-on-restart" and expected_state["disk"] in (2, 5):
                    pending = "baseline" if expected_state["disk"] == 2 else "candidate"
                    assert pending in page.locator("#reader-note").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for summary in page.locator("details summary").all():
        if summary.is_visible():
            summary.click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Expanded overflow at {width}"
    assert page.locator("#json").is_visible()
    if "decisions" in info:
        decisions = info["decisions"]
        assert page.locator("#decision-status").is_visible()
        assert page.locator("#signals input").count() == 4
        assert page.locator("#case-choice option").count() == 6
        assert f"{decisions['summary']['comparisons']:,}" in page.locator("#comparison").inner_text()
        combinations = page.evaluate("""() => {
            const results = [], input = document.querySelector('#case-choice');
            const flags = Array.from(document.querySelectorAll('#signals input'));
            for (const option of input.options) {
                input.value = option.value;
                for (let mask = 0; mask < 16; mask += 1) {
                    flags.forEach((flag,i) => flag.checked = !!(mask & (1<<i)));
                    input.dispatchEvent(new Event('change'));
                    results.push([option.value, mask, document.querySelector('#decision-status').textContent,
                        document.querySelector('#decision-labels').textContent,
                        document.documentElement.scrollWidth <= innerWidth]);
                }
            }
            return results;
        }""")
        assert len(combinations) == 96
        for key, mask, caption, labels, fits in combinations:
            expected = decisions["choices"][key][mask]
            assert fits and caption.endswith("Exit "+str(expected["exit"])), (width, key, mask, caption)
            assert labels.startswith("TLA+ "+expected["model"]+" · Rust "+expected["status"])
            assert all(reason in labels for reason in expected["reasons"])
        page.locator("#case-choice").select_option("correct")
        for box in page.locator("#signals input").all():
            box.uncheck()
        assert page.locator("#decision-status").inner_text().endswith("Exit 0")
        page.locator('#signals input[value="cancelled"]').press("Space")
        assert page.locator("#decision-status").inner_text().endswith("Exit 130")
        page.locator("#case-choice").select_option("pending")
        assert page.locator("#decision-status").inner_text().endswith("Exit 6")
        if shots and width in (390, 1280):
            page.locator("#decisions").screenshot(path=shots/f"decisions-{width}.png")
    if shots and width == 1280:
        page.screenshot(path=shots / "expanded.png", full_page=True)
    assert not failures, failures
    print(f"{width}px   7 attempts, filters, counterexamples, keyboard, downloads and layout OK")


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
            for scheme, contrast in [("dark", "none"), ("light", "active")]:
                page = context.new_page()
                page.set_viewport_size({"width": 1280, "height": 960})
                page.emulate_media(color_scheme=scheme, forced_colors=contrast)
                page.set_content(args.html.read_text(encoding="utf-8"), wait_until="load")
                page.get_by_role("radio", name="Python · Agent").focus()
                page.keyboard.press("ArrowRight")
                assert page.get_by_role("radio", name="Python · Recipe").is_checked()
                assert page.locator("#after line[marker-end]").count() == 1
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if args.shots:
                    page.screenshot(path=args.shots / f"overview-{scheme}-{contrast}.png")
                page.close()
            assert not issues, issues
            print("Dark mode and forced colors OK")
            context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()

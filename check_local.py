"""Offline render tests of the companion help and Linux download paths. Never send a request."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import unquote, urlparse
from playwright.sync_api import sync_playwright

from local_overlay import HASH, NAME, require

ORIGIN = "https://preview.invalid"


def check_rows(path, text):
    meta, first, *rows = map(json.loads, path.read_bytes().splitlines())
    require(meta["schema"] == "bolt.local.launch-summary/2" and meta["rounds"] == len(rows) == 100
            and meta["percentiles"] == "nearest rank" and meta["warmup_pair"] == first["pair"] == 0 and meta["prepare_ns"] > 0
            and meta["options"] == dict(threads=2, guided=False, reuse_prefix=False, memory_mib=4096),
            "Unexpected warmup or preparation")
    values = [r["deferred"] for r in rows]
    elapsed = sorted(r["ns"]/1e6 for r in values)
    pss = sorted((r["app_pss_kib"] + r["peer_pss_kib"]) / 1024 for r in values)[49]
    require(f"{elapsed[49]:.1f} ms at the median and {elapsed[94]:.1f} ms at p95" in text
            and f"{pss:.1f} MiB of proportional set size" in text
            and f"profile creation took {meta['prepare_ns']/1e9:.1f} seconds" in text
            and "Optional guidance and prompt reuse were off." in text, "Different published measurements")


def inspect(site, chromium, out=None):
    site = site.resolve(strict=True)
    if out is not None:
        out.mkdir(exist_ok=True)
    errors = []

    def traffic(route):
        u = urlparse(route.request.url)
        path = (site/unquote(u.path.lstrip("/"))).resolve()
        if (u.scheme, u.hostname) == ("https", "preview.invalid") and site in path.parents and path.is_file():
            route.fulfill(path=path)
        else:
            errors.append("External or missing asset " + u.path)
            route.abort()

    with sync_playwright() as pw:
        client = pw.chromium.launch(executable_path=chromium, headless=True,
                                    args=["--disable-webgl", "--disable-background-networking"])
        context = client.new_context(reduced_motion="reduce", service_workers="block",
                                     permissions=["clipboard-write", "clipboard-read"])
        context.route("**/*", traffic)
        page = context.new_page()
        page.set_default_timeout(7500)
        page.on("pageerror", lambda x: errors.append(str(x)))
        page.goto(ORIGIN+"/index.html#download")
        page.get_by_role("link", name="Bolt Local for Linux").click()
        page.wait_for_url(ORIGIN+"/local.html")
        require(page.get_by_role("heading", level=1).count() == 1, "Heading count")
        page.evaluate("document.fonts.ready")
        sizes = [(320, 720), (360, 800), (390, 844), (480, 896), (620, 895), (750, 1030),
                 (800, 870), (801, 870), (880, 850), (960, 880), (990, 810), (1024, 900),
                 (1256, 849), (1440, 900), (1920, 1100)]
        for width, height in sizes:
            page.set_viewport_size(dict(width=width, height=height))
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_function("""async () => {
                const chosen = matchMedia('(max-width: 680px)').matches ? 'coast-phone.webp' : 'coast.webp';
                if (!document.querySelector('.window img').currentSrc.endsWith(chosen)) return false;
                const images = [...document.images];
                if (!images.every(e=>e.complete && e.naturalWidth)) return false;
                try {
                    await Promise.all(images.map(e=>e.decode()));
                    return true;
                } catch { return false; }
            }""")
            if out and width in [320,390,801,1256]:
                page.screenshot(path=out/f"local-{width}.png")
            for open_ in (True, False):
                page.evaluate("v=>document.querySelectorAll('details').forEach(t=>t.open=v)", open_)
                # Test the anchor in the actual viewport. An element screenshot scrolls
                # the whole section under the sticky header on short screens.
                page.locator("#example").evaluate(
                    'e => e.scrollIntoView({block:"start",behavior:"instant"})')
                bar = page.locator("header").bounding_box()
                top = page.locator("#example .eyebrow").bounding_box()
                title = page.locator("#example-title").bounding_box()
                require(top["y"] >= bar["y"] + bar["height"]
                        and title["y"] + title["height"] < height, f"Hidden example at {width}px")
                if out and open_ and width in (390, 1256):
                    page.screenshot(path=out/f"local-example-{width}.png")
                page.evaluate("window.scrollTo(0,0)")
                crowded = page.evaluate("""() => [...document.querySelectorAll(
                    "body,main,header,.header-inner,.departure,.lead,.grid,pre,footer,.verify,.sample,li,button,summary,h1"
                    )].filter(t=>t.clientWidth > 0 && t.scrollWidth > t.clientWidth+1)
                    .map(e=>[e.tagName,e.className,e.clientWidth,e.scrollWidth])""")
                require(not crowded, f"Layout at {width}x{height} open={open_} {crowded}")
            if width == 390:
                menu = page.get_by_role("button", name="Open navigation")
                menu.click()
                page.get_by_role("link", name="Example", exact=True).click()
                page.wait_for_url("**/local.html#example")
                require(menu.get_attribute("aria-expanded") == "false", "Mobile nav did not close")
                require(page.locator("#example-title").bounding_box()["y"]
                        >= page.locator("header").bounding_box()["height"], "Title hidden by header")
                page.goto(ORIGIN+"/local.html")
        page.get_by_text("Verify download", exact=True).click()
        page.get_by_role("button", name="Copy SHA-256").click()
        page.wait_for_function("document.querySelector('#notice').textContent === 'SHA-256 copied'")
        require(page.evaluate("navigator.clipboard.readText()") == HASH, "Wrong checksum")
        page.get_by_role("button", name="Copy question").click()
        page.wait_for_function("document.querySelector('#notice').textContent === 'Question copied'")
        require(page.evaluate("navigator.clipboard.readText()") == page.locator("#prompt").text_content(),
                "Unexpected text copied")
        page.get_by_text("Check the answer", exact=True).click()
        require(page.get_by_text("Line 5 covers", exact=False).is_visible(), "Missing witness")
        # A real Chromium download leaves the route interceptor. Validate the exact
        # browser-visible links and stream their intercepted contents in this offline test.
        page.get_by_text("Why does the first answer take longer?", exact=True).click()
        for name in [NAME, "Bolt-Local-SHA256SUMS.txt", "Bolt-Local-startup.jsonl"]:
            link = page.locator(f'a[download][href="downloads/{name}"]')
            require(link.is_visible(), "Missing download")
            digest = link.evaluate("""async a => {
                const data = await (await fetch(a.href)).arrayBuffer();
                return [...new Uint8Array(await crypto.subtle.digest('SHA-256', data))]
                    .map(v=>v.toString(16).padStart(2,'0')).join('');
            }""")
            path = site/"downloads"/name
            require(digest == sha256(path.read_bytes()).hexdigest(), "Unexpected browser payload")
            if name == NAME:
                require(digest == HASH, "Invalid binary")
            elif name.endswith(".txt"):
                require(path.read_text() == f"{HASH}  {NAME}\n", "Invalid checksum file")
            else:
                check_rows(path, page.locator("body").inner_text())
        page.evaluate("Object.defineProperty(navigator, 'clipboard', {value: undefined})")
        page.locator('button[data-copy="digest"]').click()
        page.wait_for_function("document.querySelector('#notice').textContent.startsWith('Use your')")
        require(page.evaluate("getSelection().toString()") == HASH, "Manual copy unavailable")
        context.close()
        client.close()
        require(not errors, str(errors))
    print("Checked", len(sizes), "viewports with details open and closed, phone navigation, copy controls,"
          " fallback selection and three exact download payloads.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("dist"))
    parser.add_argument("--chromium", type=Path, default=Path("/usr/bin/chromium"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    inspect(args.site, args.chromium, args.out)

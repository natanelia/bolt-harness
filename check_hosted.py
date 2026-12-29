#!/usr/bin/env python3
"""Drive the prepared private site in Chromium with all requests served from disk."""

import argparse
import hashlib
import http.server
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlparse

from playwright.sync_api import sync_playwright

TABS = {"start": "welcome", "answer": "answer", "draft": "draft", "change": "patch"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def receive(page, link, expected, name, timeout=15000):
    with page.expect_download(timeout=timeout) as event:
        link.click()
    item = event.value
    check(item.suggested_filename == name, f"Unexpected filename for {name}")
    error = item.failure()
    check(error is None, f"Could not save {name} ({error})")
    check(digest(item.path()) == expected, f"Hash mismatch for {name}")
    item.delete()


@contextmanager
def host(root, visits):
    # Anchor downloads can take a separate path in Chromium. Use an actual
    # loopback server with a fresh port and only the verified static files.
    names = {file.relative_to(root).as_posix() for file in root.rglob("*")
             if file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(root)}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def do_GET(self):
            name = unquote(urlparse(self.path).path.removeprefix("/"))
            if self.headers.get("Host") != authority or name not in names:
                self.send_error(404)
                return
            visits.append(name)
            super().do_GET()

        def do_HEAD(self):
            self.send_error(405)

        def log_message(self, *_):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as endpoint:
        authority = f"127.0.0.1:{endpoint.server_port}"
        worker = threading.Thread(target=endpoint.serve_forever, daemon=True)
        worker.start()
        try:
            yield "http://" + authority
        finally:
            endpoint.shutdown()
            worker.join(timeout=2)


def verify(directory, executable):
    root = directory.resolve(strict=True)
    errors, visits = [], []
    sums = {}
    for row in (root / "downloads/SHA256SUMS").read_text().splitlines():
        pin, name = row.split("  ")
        check(name not in sums and len(pin) == 64, "Unexpected checksum data")
        sums[name] = pin
    check(len(sums) == 3 and "bolt-measurements.zip" in sums, "Missing download checksums")

    def serve(route):
        if not route.request.url.startswith(origin + "/") or route.request.method != "GET":
            errors.append("Unexpected request")
            route.abort()
            return
        route.continue_()

    with host(root, visits) as origin, sync_playwright() as driver:
        browser = driver.chromium.launch(
            executable_path=executable, headless=True, args=["--disable-webgl", "--disable-background-networking"])
        client = browser.new_context(accept_downloads=True, reduced_motion="reduce", service_workers="block")
        client.route("**/*", serve)
        page = client.new_page()
        page.on("pageerror", lambda _: errors.append("Script error"))
        page.set_default_timeout(8000)
        try:
            for form, width in (("desktop", 1256), ("phone", 390)):
                page.set_viewport_size({"width": width, "height": 844})
                page.goto(origin + "/index.html#screenshots")
                for tab, stem in TABS.items():
                    page.locator("#view-" + tab).click()
                    frame = page.locator("#screen-" + tab)
                    picture = frame.locator("img")
                    picture.scroll_into_view_if_needed()
                    picture.evaluate("img => img.decode()")
                    path = f"assets/terminal/{form}/{stem}.svg"
                    check(picture.evaluate("img => img.currentSrc") == origin + "/" + path, "Wrong responsive shot")
                    receive(page, frame.locator("[download]:visible"), digest(root / path), f"Bolt-{tab}-{form}.svg")
            page.goto(origin + "/index.html#bedrock")
            page.locator('#bedrock a[href="bedrock.html"]').click()
            page.wait_for_url(origin + "/bedrock.html")
            check(page.locator(".aws-example code").inner_text() == "/login bedrock",
                  "Bedrock setup does not start in Bolt")
            page.get_by_role("link", name="Get Bolt", exact=True).click()
            page.wait_for_url(origin + "/index.html#download")
            check(page.locator("#bash-line").inner_text().strip() ==
                  "curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash",
                  "Wrong install command")
            check(page.locator("#download a[download]").count() == 0, "Unexpected alternate installer")
            for name, pin in sums.items():
                if name.endswith("-source.zip") and (root / "source.html").is_file():
                    page.goto(origin + "/measurements.html")
                    page.locator('a[href="source.html"]').first.click()
                    page.wait_for_url(origin + "/source.html")
                    receive(page, page.locator("#get"), pin, name, 90000)
                    continue
                if name.endswith("-linux-guest.tar.gz"):
                    continue
                if name == "bolt-measurements.zip":
                    page.goto(origin + "/measurements.html")
                else:
                    page.goto(origin + "/index.html#download")
                link = page.locator(f'a[href="downloads/{name}"][download]:visible').last
                receive(page, link, pin, name)
            page.goto(origin + "/index.html#download")
            page.get_by_text("Can Bolt run my tests?", exact=True).click()
            page.locator('a[href="guest.html"]').click()
            page.wait_for_url(origin + "/guest.html")
            guest, = (name for name in sums if name.endswith("-linux-guest.tar.gz"))
            receive(page, page.locator("#get"), sums[guest], guest, 90000)
            check(page.locator("#ready").is_visible() and "SHA-256 matched." in page.locator("#note").inner_text(),
                  "Guest unavailable after download")
            parts = [name for name in visits if name.startswith("downloads/guest-")]
            count = len(list((root / "downloads").glob("guest-*.bin")))
            check(count > 1 and parts == [f"downloads/guest-{i:02}.bin" for i in range(1, count + 1)],
                  "Incomplete or duplicate guest download")
            check(not errors, f"Unexpected page or request errors ({len(errors)})")
            print(f"Verified 8 screenshots and 3 downloads in Chromium, including the guest rebuilt from {count} parts.")
        finally:
            client.close()
            browser.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("site", type=Path)
    args.add_argument("--chromium", type=Path)
    options = args.parse_args()
    verify(options.site, options.chromium)

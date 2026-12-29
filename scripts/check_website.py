#!/usr/bin/env python3
"""Offline website checks. Playwright is optional. Never run project code or download packages."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import shutil
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
# Validate the deployed build independently of unreleased controller changes.
PUBLISHED = "5.0.0-alpha.14"
INSTALLER = f"Bolt-{PUBLISHED}-macos-universal.pkg"
PAGES = ("index.html", "measurements.html", "checkout.html")
HEADLINE = "From intent to code."
EXAMPLES = (("find", "checkout", "A", "Fix a bug"),
            ("fix", "catalog", "Let", "Build a feature"),
            ("review", "web", "Why", "Explore code"))


def require(condition, message):
    if not condition:
        raise SystemExit(message)


class Markup(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.ids = set()
        self.links = []
        self.parts = []
        self.headlines = []
        self.example_links = []
        self.examples = []
        self.scene_depth = 0
        self.capture = None
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_data(self, data):
        self.parts.append(data)
        if self.scene_depth:
            self.examples[-1]["body"].append(data)
        if self.capture:
            self.capture[1].append(data)

    def handle_endtag(self, tag):
        if self.capture and self.capture[0] == tag:
            self.capture = None
        if tag == "div" and self.scene_depth:
            self.scene_depth -= 1

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        classes = attrs.get("class", "").split()
        if tag == "br":
            self.handle_data(" ")
        if tag == "h1":
            self.headlines.append([])
            self.capture = (tag, self.headlines[-1])
        if tag == "a" and attrs.get("href") == "index.html#demo":
            self.example_links.append([])
            self.capture = (tag, self.example_links[-1])
        if tag == "div" and "scene" in classes:
            require(not self.scene_depth, "Nested project examples")
            self.examples.append(dict(anchor=attrs.get("id"), project=attrs.get("data-project"), body=[]))
            self.scene_depth = 1
        elif tag == "div" and self.scene_depth:
            self.scene_depth += 1
        if "cmd" in classes:
            require(self.scene_depth, "Unscoped user request outside the project examples")
        if self.scene_depth:
            example = self.examples[-1]
            for key in ("cmd", "diff", "passed"):
                if key in classes:
                    require(key not in example and not self.capture, f"Repeated or nested {key} in {example['project']}")
                    example[key] = []
                    self.capture = (tag, example[key])
        if "id" in attrs:
            require(attrs["id"] not in self.ids, f"Duplicate id in {self.path}: {attrs['id']}")
            self.ids.add(attrs["id"])
        for key in ("src", "href"):
            if key in attrs:
                self.links.append((tag, attrs[key]))
        if "srcset" in attrs:
            for entry in attrs["srcset"].split(","):
                require(entry.strip(), f"Empty image candidate in {self.path}")
                self.links.append((tag, entry.split()[0]))
        for key in ("aria-controls", "aria-labelledby", "aria-describedby"):
            for target in attrs.get(key, "").split():
                self.links.append((tag, "#" + target))


def downloads(names, required):
    version = PUBLISHED
    require(f'Legacy downloads · Unsigned preview · {version}</strong>' in (SITE/"index.html").read_text(encoding="utf-8"),
            "Homepage must disclose the signed status and version of the direct download")
    artifacts = ("app-linux-x86_64.tar.gz", "app-linux-arm64.tar.gz", "app-macos-universal.tar.gz",
                 "app-windows-x86_64.zip", "app-windows-arm64.zip", "source.zip", "linux-guest.tar.gz")
    expected = {f"Bolt-{version}-preview-{name}" for name in artifacts}
    expected.update(("bolt-measurements.zip", "SHA256SUMS", INSTALLER))
    require(f'href="downloads/{INSTALLER}" data-os="macOS" download' in (SITE/"index.html").read_text(),
            "The automatic macOS download must use the verified installer")
    require(expected == names, f"Unexpected or missing download links: {sorted(expected ^ names)}")
    folder = SITE / "downloads"
    missing = {name for name in names if not (folder/name).is_file()}
    require(not required or not missing, f"Unstaged downloads: {sorted(missing)}")
    for name in names - missing:
        require((folder/name).stat().st_size, f"Empty download: {name}")
    if not required:
        print(f"Checked {len(names)} download links ({len(missing)} unstaged).")
        return

    sums = {}
    for line in (folder/"SHA256SUMS").read_text(encoding="utf-8").splitlines():
        entry = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](?:\./)?(.+)", line)
        require(entry and entry[2] not in sums, "Malformed or duplicate SHA256SUMS entry")
        sums[entry[2]] = entry[1].lower()
    record = json.loads((ROOT / "evidence/alpha14/downloads/installer.json").read_bytes())
    require(record["file"] == INSTALLER and sums.get(INSTALLER) == record["sha256"],
            "Unexpected macOS installer digest")
    for name in sorted(names - {"SHA256SUMS"}):
        digest = hashlib.sha256()
        with (folder/name).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        require(sums.get(name) == digest.hexdigest(), f"Missing or wrong SHA-256 for {name}")
    print(f"Matched {len(names)-1} staged downloads to SHA256SUMS.")


def check_open_chats():
    raw = (SITE/"assets/open-chats.txt").read_bytes()
    data = json.loads(raw)
    releases = json.loads((ROOT/"evidence/alpha14/downloads/gate-replay.json").read_bytes())
    samples = data["samples"]
    require(data["version"] == PUBLISHED and data["binary"] in json.dumps(releases)
            and data["driver"] == hashlib.sha256((ROOT/"scripts/bench_open_chats.py").read_bytes()).hexdigest()
            and len(samples) == 100 and all(len(r["ten_kib"]) == 10 for r in samples),
            "Invalid open-chat benchmark provenance or sample count")
    home = (SITE/"index.html").read_text()
    table = (SITE/"measurements.html").read_text().split('id="open-chats"', 1)[1].split("</section>", 1)[0]
    for values, unit, scale, hero in (
        ([r["prompt_ns"] for r in samples], "ms", 1e6, True),
        ([r["solo_kib"] for r in samples], "MiB", 1024, False),
        ([sum(r["ten_kib"]) for r in samples], "MiB", 1024, True),
    ):
        values.sort()
        median, tail = (f"{values[i]/scale:.2f} {unit}" for i in (49, 94))
        require(values[0] > 0 and f"<td>{median}</td><td>{tail}</td>" in table
                and (not hero or f"<b>{median}</b>" in home), "Stale open-chat figure")


def check_examples(pages):
    """Each independent request must show only its own evidence and one user turn."""
    for name, page in pages.items():
        text = " ".join("".join(page.parts).split())
        shell = re.search(r"(?:\.[/\\](?:nymcode(?:\.exe)?|compare\.sh)\b|\bnymcode (?:chat|tui|code|doctor|read|fix|sessions)\b"
                          r"|\bpython3 |--(?:base|read|file|recorded|version|help)\b)", text)
        require(not shell, f"Unexpected shell example on {name}")
    for name, count in (("checkout.html", 2), ("measurements.html", 1)):
        labels = pages[name].example_links
        require(len(labels) == count and all("examples" in "".join(parts).lower() for parts in labels),
                f"The links back to the examples on {name} must point to index.html#demo")
    page = pages["index.html"]
    home = " ".join("".join(page.parts).split())
    require([" ".join("".join(parts).split()) for parts in page.headlines] == [HEADLINE]
            and "AI coding harness for your terminal" in home, "Missing NymCode headline or harness description")
    require("A local script simulated a model" in "".join(pages["checkout.html"].parts),
            "The detailed checkout walkthrough must identify the simulation")
    require(not any(note in home for note in ("Sample projects, condensed", "Captured offline in NymCode", "No model calls.")),
            "Keep capture and benchmark methodology in the detailed documentation")
    for name in PAGES:
        markup = (SITE/name).read_text()
        require('href="glass.css"' in markup and "glass.js" not in markup,
                f"Navigation must use CSS glass on {name}")
    require("backdrop-filter:" in (SITE/"glass.css").read_text()
            and not (SITE/"glass.js").exists() and not (SITE/"assets/glass/engine.js").exists(),
            "Keep navigation styling independent of the old canvas renderer")
    require(all(term in home for term in (
        "4 tests passed", "A $30 voucher leaves $5.50 to pay.", "shop/pricing.py +1 −1")),
        "The homepage sample must match the checkout example")
    require(all(term in home for term in (
        "Read only", "Trusted", "Sandboxed", "across folders", "private copies",
        "No direct saves or host commands", "Full access", "delete files", "network", "this chat only")),
        "The permissions summary must disclose the scope of direct commands")
    require(not re.search(r"(?<![\w/])/(?:read|file|test|review|check|run)\b", home, re.I),
            "Agent activity must not be presented as a chain of user commands")
    require(len(page.examples) == len(EXAMPLES), "Expected three independent project examples")
    checks = {"checkout": check_pricing, "catalog": check_catalog, "web": check_route}
    for data, (anchor, project, prompt, _) in zip(page.examples, EXAMPLES):
        require((data["anchor"], data["project"]) == (anchor, project), f"Unexpected project for #{anchor}")
        require({"cmd", "diff", "passed"} <= data.keys(), f"Missing request, excerpt or outcome for {project}")
        example = {key: " ".join("".join(data[key]).split()) for key in ("cmd", "diff", "passed", "body")}
        commands = re.findall(r"(?<![\w/])/[a-z][\w-]*(?![\w/-])", example["body"], re.I)
        require(example["cmd"].startswith(prompt + " ") and not commands,
                f"{project} must take one request without user tool calls")
        checks[project](**example)


def check_pricing(cmd, diff, passed, body):
    release = ROOT / "evidence/alpha12"
    result = json.loads((release / "offline/repair.json").read_bytes())
    patch = (release / "pricing/checkout.patch").read_bytes()
    require(result["patch_sha256"] == hashlib.sha256(patch).hexdigest() and
            result["checkout_unchanged"] is True and result["inference"] is False,
            "The demo needs the recorded private patch from the scripted checkout repair")
    for key in ("fix", "check"):
        receipt = result[key]
        before, after = receipt["before"]["example"], receipt["after"]
        require(receipt["status"] == "verified" and receipt["host_changes"] is False
                and not receipt["unresolved_effects"] and before["actual"] == "assertion"
                and before["name"].endswith(".test_voucher_cannot_pay_shipping")
                and before["diagnostic"] == "0 != 550" and not after["failures"]
                and before["name"] == after["example"]["name"] and after["example"]["actual"] == "pass"
                and before["inventory"] == after["example"]["inventory"] and not after["skips"]
                and after["passed"] == after["total"] == 4, "Unexpected outcome for the checkout demo")
    require(result["fix"]["candidate"] == result["check"]["candidate"], "Checkout revision mismatch")
    lines = patch.decode().splitlines()
    source = (ROOT / "examples/checkout/shop/pricing.py").read_text(encoding="utf-8").splitlines()
    changed = [line for line in lines[3:] if line.startswith(("+", "-"))]
    require(lines[:2] == ["--- a/shop/pricing.py", "+++ b/shop/pricing.py"]
            and [line[:1] for line in changed] == ["-", "+"] and changed[0][1:] == source[6],
            "The demo requires one replacement on line 7 of shop/pricing.py")
    excerpt = " ".join(line[0] + " " + line[1:].strip() for line in changed)
    require(diff == excerpt and passed == "All 4 checkout tests passed"
            and all(term in cmd for term in ("$30", "voucher", "$24", "shipping"))
            and all(term in body for term in ("shop/pricing.py · line 7", "$5.50 instead of $0.00")),
            "The displayed checkout repair differs from the recorded result")


def check_catalog(cmd, diff, passed, body):
    from check_evidence import bundle

    folder = ROOT / "evidence/mcp-session/catalog-patch"
    receipt = json.loads((folder / "receipt.json").read_bytes())
    bundle("mcp-session/catalog-patch", receipt)
    files = [line[6:] for line in (folder / "change.patch").read_text(encoding="utf-8").splitlines()
             if line.startswith("+++ b/")]
    contract = json.loads((ROOT / "examples/catalog/acceptance.json").read_bytes())
    case = contract["cases"][0]
    after = receipt["after"]
    require(contract["entry"] == "src/search.ts" and contract["function"] == "search"
            and receipt["intent"] == "fix" and not receipt["host_changes"] and not receipt["unresolved_effects"]
            and after["revision"] == receipt["candidate"] and not after["skips"] and not after["failures"]
            and after["passed"] == after["total"] == len(contract["cases"]) == 7,
            "Expected seven verified catalog checks")
    for phase in ("before", "after"):
        example = receipt[phase]["example"]
        require(example["name"] == case["name"] and example["input"] == case["args"]
                and example["actual"] == case[phase] and example["expected"] == case["after"]
                and example["arguments_unchanged"], f"Catalog {phase} results differ from the sample")
    products, query = case["args"]
    names = {p["sku"]: p["name"] for p in products if p["active"]}
    before, updated = [", ".join(names[sku] for sku in case[phase]) for phase in ("before", "after")]
    require(files == ["src/search.ts", "src/terms.ts"] and all("Edited " + path in body for path in files)
            and all(term in cmd for term in ("Café", query, "spaces", "inactive"))
            and f"Results for “{query}”" in body and diff == f"- {before} + {updated}" and before != updated
            and [p["name"] for p in products if not p["active"]] == ["Café latte"]
            and "Café latte stays hidden" in body and passed in ("All 7 search checks passed", "All 7 search tests passed"),
            "Catalog edits, visible products or check count differ from the saved search repair")


def check_route(cmd, diff, passed, body):
    folder = ROOT / "examples/web"
    contract = json.loads((folder / "acceptance.json").read_bytes())
    case = contract["cases"][0]
    source = (folder / "src/route.mjs").read_text(encoding="utf-8").splitlines()
    require(contract["entry"] == "src/route.mjs" and contract["function"] == "buildUrl"
            and case["name"] == "slash in data" and case["args"][1] == ["abc/def"]
            and "product ID" in cmd and "slash" in cmd and cmd.endswith("?")
            and "src/route.mjs · line 2" in body and diff == source[1].strip()
            and all(case[key].partition("?")[0] in body for key in ("before", "after"))
            and passed == "No files changed" and "Edited " not in body and "passed" not in body,
            "The read-only URL explanation must match the web sample without claiming a change")


SCREENS = {"start": "welcome", "answer": "answer", "draft": "draft", "change": "patch"}


def check_screenshots(home, binary):
    """Verify published dimensions, hashes and outcomes without starting NymCode."""
    version = "5.0.0-alpha.16"
    driver = hashlib.sha256((ROOT / "scripts/render_chat.py").read_bytes()).hexdigest()
    fingerprints = set()
    for form, columns in (("desktop", 80), ("phone", 52)):
        folder = SITE / "assets/terminal" / form
        report = json.loads((folder / "capture.json").read_bytes())
        require(report["schema"] == "bolt.chat-capture/1" and report["columns"] == columns
                and report["version"] == version and report["driver_sha256"] == driver
                and report["provider"] == "scripted local peer" and report["inference"] is False
                and re.fullmatch("[0-9a-f]{64}", report["binary_sha256"]), f"Invalid {form} capture")
        fingerprints.add(report["binary_sha256"])
        images = report["images"]
        require(set(images) == set(SCREENS.values()) and images["answer"]["status"] == "answered"
                and images["answer"]["citations"] == ["shop/pricing.py:6", "shop/shipping.py:4"]
                and images["answer"]["host_changes"] is False and images["patch"]["status"] == "partial"
                and images["draft"]["host_changes"] is False and images["draft"]["status"] == "partial"
                and images["draft"]["private_edits"] == 1 and images["draft"]["checks"] == 0
                and images["patch"]["checks"] == 0 and images["patch"]["host_changes"] is True,
                f"Unexpected {form} evidence")
        for name, meta in images.items():
            file = folder / (name + ".svg")
            image = file.read_bytes()
            path = file.relative_to(SITE).as_posix()
            require(hashlib.sha256(image).hexdigest() == meta["sha256"]
                    and f'viewBox="0 0 {meta["width"]} {meta["height"]}"'.encode() in image
                    and (name != "draft" or (b"Sandboxed" in image and b"No project files were saved." in image))
                    and (name != "patch" or (b"Unverified patch" in image and b"Saved to project" in image))
                    and ("source" if form == "phone" else "img", path) in home.links
                    and home.links.count(("a", path)) == 2, f"Broken screenshot or links for {path}")
    require(len(fingerprints) == 1, "Phone and desktop sessions must use the same build")
    if binary:
        with binary.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() in fingerprints,
                    "Screenshots do not match the supplied NymCode executable")
    print("Verified eight terminal captures and their evidence.")


def static_checks(require_downloads, binary=None):
    pages = {name: Markup(SITE/name) for name in PAGES}
    pages["bedrock.html"] = Markup(SITE/"bedrock.html")
    files = set()
    for name, page in pages.items():
        for tag, link in page.links:
            url = urlsplit(link)
            if tag == "a" and url.scheme == "https":
                continue  # External citations are not page resources. Never fetch them.
            require(not url.scheme and not url.netloc, f"External resource in {name}: {link}")
            path = unquote(url.path) or name
            require(not path.startswith("/") and ".." not in path.split("/"), f"Invalid link: {link}")
            if path.startswith("downloads/"):
                files.add(path.removeprefix("downloads/"))
            else:
                require((SITE/path).is_file(), f"Missing file linked from {name}: {link}")
            if url.fragment:
                require(path in pages and unquote(url.fragment) in pages[path].ids,
                        f"Missing anchor linked from {name}: {link}")
    check_open_chats()
    check_examples({name: pages[name] for name in PAGES})
    guide = "".join(pages["bedrock.html"].parts)
    require(all(x in guide for x in ("/login bedrock", "AWS profile", "SSO", "hidden prompt",
            "AWS charges apply", "/login status", "/logout"))
            and all(x not in guide for x in ("AWS_BEARER_TOKEN_BEDROCK", "nymcode chat", "--allow-metered")),
            "Bedrock setup must explain in-chat profile and key selection, billing and logout")
    require("/login bedrock" in "".join(pages["index.html"].parts), "Missing in-chat Bedrock command")
    check_screenshots(pages["index.html"], binary)
    print("Checked three product pages, the setup guide, local assets, anchors and all three project examples.")
    downloads(files, require_downloads)


# All routes are intercepted. No web server, signed-in session or OS clipboard.
ORIGIN = "https://nymcode.invalid/"


def fits(page, label):
    size = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    require(size <= 0, f"Horizontal overflow of {size}px at {label}")


def check_bedrock(page):
    page.goto(ORIGIN + "index.html#bedrock")
    faq = page.locator("details#bedrock")
    require(faq.evaluate("node => node.open"), "The Bedrock deep link must open the answer")
    faq.locator('a[href="bedrock.html"]').click()
    page.wait_for_url(ORIGIN + "bedrock.html")
    page.evaluate("document.fonts.ready")
    require(page.locator(".aws-example code").inner_text() == "/login bedrock",
            "The sign-in command must be copyable without a shell prompt")
    page.locator(".aws-help summary").focus()
    page.keyboard.press("Enter")
    require(page.locator(".aws-help[open] code").all_text_contents() == ["~/.aws/config", "~/.aws/credentials"],
            "Keyboard users need the AWS shared file locations")
    for width in (320, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 800})
        fits(page, f"Bedrock guide {width}")
        require(page.locator(".aws-example").evaluate(
                "node => node.scrollWidth <= node.clientWidth"), "Account choices overflow")
    page.get_by_role("link", name="Get NymCode").click()
    page.wait_for_url(ORIGIN + "index.html#download")


def check_example_tabs(page):
    """The links remain usable as anchors even with scripting disabled."""
    labels = page.locator(".stops a strong").all_text_contents()
    anchors = page.locator(".stops a").evaluate_all("links => links.map(a => a.hash)")
    require(labels == [item[3] for item in EXAMPLES] and anchors == ["#" + item[0] for item in EXAMPLES],
            "Example labels and project links disagree")
    requests = page.locator("#demo .cmd").all_text_contents()
    require([s.strip().partition(" ")[0] for s in requests] == [item[2] for item in EXAMPLES],
            "Each project needs its own single request")


def check_active_example(page, number):
    anchor, project, prompt, _ = EXAMPLES[number - 1]
    scene = page.locator("#" + anchor)
    tab = page.locator(f"#step-{number}")
    require(scene.is_visible() and page.locator(".scene:visible").count() == 1
            and scene.locator(".cmd:visible").inner_text().strip().startswith(prompt + " ")
            and scene.locator(".passed").is_visible() and scene.locator(".diff").is_visible()
            and tab.get_attribute("aria-controls") == anchor and tab.get_attribute("aria-selected") == "true"
            and page.locator(".t-bar span").inner_text() == "~/" + project,
            f"Selected example must show the {project} prompt, outcome, and project title")
    require(scene.evaluate("e => e.scrollWidth <= e.clientWidth + 1"),
            f"{project} example overflow at {page.viewport_size['width']}px")


def check_bar_preview(page):
    """Generate valid TUI field names and use only values from the saved local example."""
    receipt = json.loads((ROOT / "evidence/alpha12/offline/repair.json").read_bytes())["fix"]
    require(receipt["provider"] == "local" and receipt["usage"]["edits"] == 1 and
            receipt["guest_profile"].startswith("linux-amd64/"), "Unexpected status line sample")
    fields = {"edits": "1 edit", "patch": f"{receipt['patch_bytes']} B patch",
              "elapsed": f"{receipt['elapsed_us']/1e6:.2f}s", "sandbox": "Linux guest"}
    source = (ROOT / "src/chat/statusline.rs").read_text(encoding="utf-8")
    require(all(f'"{field}"' in source for field in ("provider", *fields)), "Unknown TUI field")
    form = page.locator(".bar-preview")
    require(form.locator("input:checked").evaluate_all("inputs => inputs.map(i => i.value)") == ["edits", "patch"],
            "Unexpected default bottom bar example")
    # Start with all four, clear the bar down to the provider, then restore its original state.
    selected = {"edits", "patch"}
    for name in ("elapsed", "sandbox", *fields, "edits", "patch"):
        form.locator(f'input[value="{name}"]').press("Space")
        selected.symmetric_difference_update([name])
        command = " ".join(["/statusline provider"] + [key for key in fields if key in selected])
        preview = " · ".join(["Local"] + [fields[key] for key in fields if key in selected])
        require(form.locator("#bar-command").inner_text() == command
                and form.locator("output").inner_text() == preview, f"Wrong preview for {command}")


def check_screen(page, key, form):
    panel = page.locator("#screen-" + key)
    path = f"assets/terminal/{form}/{SCREENS[key]}.svg"
    require(panel.is_visible(), f"Expected screenshot for {key}")
    image = panel.locator("img")
    image.evaluate("e => e.decode()")
    require(image.get_attribute("alt") and image.evaluate("e => e.currentSrc") == ORIGIN + path
            and image.evaluate("""e => {
                const parent = e.parentElement;
                return e.naturalWidth > 0 && e.clientWidth === parent.clientWidth &&
                       e.clientHeight <= parent.clientHeight + 1;
            }"""), f"Unreadable or cropped {form} screenshot for {key}")
    actions = panel.locator("figcaption a:visible")
    require(actions.count() == 2 and actions.first.get_attribute("target") == "_blank"
            and actions.first.get_attribute("rel") == "noopener"
            and "in a new tab" in actions.first.get_attribute("aria-label")
            and "as SVG" in actions.last.get_attribute("aria-label")
            and actions.last.get_attribute("download") == f"NymCode-{key}-{form}.svg"
            and all(a.get_attribute("href") == path for a in actions.all()), f"Broken image actions for {key}")


def check_gallery(page):
    page.set_viewport_size(dict(width=1300, height=860))
    page.goto(ORIGIN + "index.html#screenshots")
    tabs = page.locator(".screen-tabs")
    require(tabs.get_by_role("tab").all_text_contents() == ["Start", "Answer", "Draft", "Change"],
            "Expected four screenshot controls")
    page.locator("#view-answer").focus()
    for stroke, key in (("Home", "start"), ("ArrowLeft", "change"), ("ArrowRight", "start"),
                        ("End", "change"), ("ArrowLeft", "draft"), ("ArrowLeft", "answer")):
        page.keyboard.press(stroke)
        require(tabs.locator('a[aria-selected=true]:focus').get_attribute("aria-controls") == "screen-" + key
                and page.locator("#screenshots [role=tabpanel]:visible").count() == 1,
                f"Broken keyboard or focus at screenshot {key}")
        check_screen(page, key, "desktop")

    # The narrower terminal wraps its own text. Swap files and links together,
    # including at both sides of the two-column layout breakpoints.
    for width, form in ((1181, "desktop"), (1180, "phone"), (821, "phone"), (820, "desktop"),
                        (691, "desktop"), (690, "phone"), (390, "phone"), (320, "phone"), (1440, "desktop")):
        page.set_viewport_size(dict(width=width, height=840))
        for key in SCREENS:
            page.locator("#view-" + key).click()
            check_screen(page, key, form)
        fits(page, f"terminal gallery at {width}px")
        if width in (390, 1440):
            file = SITE / "assets/terminal" / form / "patch.svg"
            with page.expect_download() as transfer:
                page.locator("#screen-change a[download]:visible").click()
            # Chromium routes normal tabs through Playwright, while its download
            # manager can cancel synthetic origins. Check its request and the
            # bytes served at the exact same URL in an isolated tab.
            failure = transfer.value.failure()
            require(failure in (None, "canceled"), f"Unexpected terminal download error: {failure}")
            if not failure:
                require(transfer.value.path().read_bytes() == file.read_bytes(), "Incorrect terminal download")
            else:
                print(f"Mock download canceled for {form}. Checking its target and standalone image bytes.")
            require(transfer.value.url == ORIGIN + file.relative_to(SITE).as_posix()
                    and transfer.value.suggested_filename == f"NymCode-change-{form}.svg",
                    "Incorrect download target or filename")
            require(page.locator("#screen-change picture").evaluate("""e => {
                e.scrollIntoView({block: "center"});
                const rect = e.getBoundingClientRect();
                const link = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
                return link?.closest("a")?.target === "_blank";
            }"""), "Tapping the screenshot must open the same full-size image")
            with page.expect_popup() as popup:
                page.locator("#screen-change a[target]:visible").click()
            tab = popup.value
            tab.wait_for_load_state()
            require(tab.url == transfer.value.url and tab.locator("svg").is_visible()
                    and tab.reload().body() == file.read_bytes(), "Standalone screenshot differs from capture")
            tab.close()
    page.goto(ORIGIN + "index.html#screen-start")
    check_screen(page, "start", "desktop")
    page.goto(ORIGIN + "index.html#screen-change")
    check_screen(page, "change", "desktop")


def check_home(page):
    """Select each project and exercise the download menu without network or timers."""
    page.goto(ORIGIN + "index.html")
    page.evaluate("document.fonts.ready")
    title = page.get_by_role("heading", level=1)
    require(" ".join(title.inner_text().split()) == HEADLINE, "Missing product headline")
    require(page.locator(".systems a[download]").count() == 5, "Incomplete native downloads")
    menu = page.locator("#platform-list")
    choices = menu.locator("a")
    require(choices.count() == 5 and not menu.is_visible(), "Incorrect platform menu")
    check_example_tabs(page)
    require(page.locator(".stops [role=tab]").count() == len(EXAMPLES), "Missing interactive project tabs")
    check_active_example(page, 1)
    for current, following in ((1, 2), (2, 3), (3, 1)):
        page.locator(f"#{EXAMPLES[current - 1][0]} .advance").click()
        check_active_example(page, following)
        require(page.locator(f"#step-{following}").evaluate("e => document.activeElement === e"),
                "Next example must move keyboard focus to its own tab")
    page.locator("#step-3").click()
    page.locator("a.sample").click()
    page.wait_for_url(ORIGIN + "index.html#demo")
    check_active_example(page, 1)
    check_bar_preview(page)
    choose = page.locator("#choose")
    choose.focus()
    page.keyboard.press("ArrowDown")
    require(choices.first.evaluate("e => document.activeElement === e"), "Dropdown keyboard entry")
    page.keyboard.press("ArrowUp")
    require(choices.last.evaluate("e => document.activeElement === e"), "Dropdown keyboard wrap")
    page.keyboard.press("Escape")
    require(choose.evaluate("e => document.activeElement === e && e.getAttribute('aria-expanded') === 'false'"),
            "Dropdown did not restore focus")
    handles = set(page.locator(".systems a").evaluate_all("a => a.map(e => e.getAttribute('href'))"))
    require(len(handles) == 5 and set(choices.evaluate_all("a => a.map(e => e.getAttribute('href'))")) == handles,
            "The menu and release links disagree")
    primary = page.locator("#download-now")
    if primary.get_attribute("download") is not None:
        require(primary.get_attribute("href") in handles, "Wrong automatic download")
    else:
        require(primary.get_attribute("href") == "#download", "Missing manual platform choice")

    for width, height in ((1920, 1080), (1440, 900), (1366, 768), (1280, 720), (1197, 789), (1024, 768), (928, 700), (834, 1194), (768, 1024),
                          (820, 700), (720, 640), (640, 820), (640, 360), (540, 940), (430, 932), (390, 844), (375, 667),
                          (360, 740), (320, 640)):
        page.set_viewport_size(dict(width=width, height=height))
        page.evaluate("window.scrollTo(0, 0)")
        page.evaluate("document.fonts.ready")
        page.locator(".hero picture img").evaluate("e => e.decode()")
        fits(page, f"homepage {width}")
        require(title.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), f"Clipped headline at {width}px")
        action, hero, headline, header = [page.locator(q).bounding_box() for q in
                                         (".hero-actions", ".hero", "h1", ".header-inner")]
        require(action["y"] + action["height"] < hero["height"] - 40
                and headline["y"] > header["height"] + header["y"], f"Clipped hero content at {width}px")
        if width >= 1280:
            sample = page.locator(".sample").bounding_box()
            require(sample["y"] + sample["height"] <= height, f"Example obscured at {width}px")
        choose.click()
        panel = menu.bounding_box()
        require(panel and panel["x"] >= 0 and panel["x"] + panel["width"] <= width,
                f"Platform menu overflow at {width}px")
        page.keyboard.press("Escape")
        if page.locator(".menu-toggle").is_visible():
            page.locator(".menu-toggle").click()
            require(page.locator("#nav").is_visible(), "Navigation did not open")
            page.keyboard.press("Escape")
            require(not page.locator("#nav").is_visible(), "Navigation still visible")
        page.locator(".play").click()
        for number, (_, project, _, _) in enumerate(EXAMPLES, 1):
            page.locator(f"#step-{number}").click()
            check_active_example(page, number)
            fits(page, f"{project} at {width}px")
        page.locator("#review .advance").click()
        require(page.locator("#find").is_visible() and page.locator("#step-1").evaluate(
            "e => document.activeElement === e"), "First example button lost focus or selected the wrong project")
        require(page.locator(".stops").evaluate("""e => {
            const box = e.getBoundingClientRect();
            return box.top >= document.querySelector(".header-inner").getBoundingClientRect().bottom &&
                   box.bottom <= innerHeight;
        }"""), "Example navigation left keyboard focus out of view")
        for key, target in (("ArrowRight", "fix"), ("End", "review"), ("Home", "find")):
            page.keyboard.press(key)
            require(page.locator("#" + target).is_visible(), f"Could not select {target} by keyboard")
    faq = page.locator("#faq details").first
    for state in (True, False):
        faq.locator("summary").press("Enter")
        require(faq.locator("p").first.is_visible() == state, "Getting started FAQ failed to toggle")
    page.locator('.header-actions a[href="#download"]').press("Enter")
    page.wait_for_url(ORIGIN + "index.html#download")
    check_downloads(page)


def check_downloads(page):
    require(page.locator("#download .systems a[download]:visible").count() == 5
            and page.locator("#download .extras a[download]:visible").count() == 4, "Incomplete downloads")
    fits(page, "download list")


def check_accessibility(page):
    """Exercise focus without a pointer or decorative artwork."""
    page.emulate_media(forced_colors="active", reduced_motion="reduce")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(ORIGIN + "index.html")
    require(not page.locator(".hero picture").is_visible() and not page.locator(".site-header canvas").count(),
            "Decorative media in forced colors")
    page.keyboard.press("Tab")
    require(page.locator(".skip-link:focus").is_visible(), "Keyboard navigation must start at skip link")
    toggle = page.get_by_role("button", name="Open navigation")
    toggle.press("Enter")
    require(page.locator("#nav a:focus").inner_text() == "Examples", "Menu did not focus first item")
    page.keyboard.press("Escape")
    require(toggle.evaluate("e => document.activeElement === e"), "Menu failed to restore keyboard focus")
    for _, _, _, label in EXAMPLES:
        require(page.get_by_role("tab", name=label).is_visible(), f"Missing accessible tab for {label}")
    for name in ("Edits", "Patch size", "Time", "Test runner"):
        require(page.get_by_role("checkbox", name=name, exact=True).is_visible(),
                f"Missing accessible control for {name}")
    page.locator("#view-answer").press("End")
    check_screen(page, "change", "phone")
    fits(page, "forced colors")
    page.emulate_media(forced_colors="none", reduced_motion="reduce")


def check_platforms(context):
    """Browser identity hints choose real download links, never synthesize URLs."""
    for platform, family, agent, expected in (
            ("MacIntel", "macOS", "macOS", "macos-universal.pkg"),
            ("Win32", "Windows", "Win64", "windows-x86_64.zip"),
            ("Win32", "Windows", "Windows ARM64", "windows-arm64.zip"),
            ("Linux x86_64", "Linux", "Linux", "linux-x86_64.tar.gz"),
            ("Linux aarch64", "Linux", "Linux", "linux-arm64.tar.gz"),
            ("iPhone", "iOS", "iPhone", "#download"),
            ("Linux aarch64", "Linux", "Android", "#download")):
        page = context.new_page()
        identity = {"platform": platform, "userAgentData": {"platform": family}, "userAgent": agent}
        page.add_init_script("for (const [name, value] of Object.entries(" + json.dumps(identity) +
                             ")) Object.defineProperty(navigator, name, {value});")
        page.goto(ORIGIN + "index.html")
        primary = page.locator("#download-now")
        require(primary.get_attribute("href") == "#download" and not primary.get_attribute("download"),
                "Never auto-download a legacy binary as NymCode")
        match = page.locator('#platform-list [data-preferred]')
        if expected == "#download":
            require(not match.count(), "Mobile clients must choose a platform")
        else:
            require(match.count() == 1 and match.get_attribute("href").endswith(expected),
                    f"Wrong legacy platform hint for {platform} {agent}")
        page.close()


def check_plain(page):
    page.set_viewport_size({"width": 320, "height": 810})
    page.goto(ORIGIN + "index.html")
    check_example_tabs(page)
    for selector in (".scene", ".cmd", ".passed", ".diff"):
        require(page.locator(f"#demo {selector}:visible").count() == len(EXAMPLES),
                f"All three examples need visible {selector} without scripts")
    require(page.locator("#demo .advance:visible").count() == 0, "Inactive example buttons without scripts")
    for key in SCREENS:
        check_screen(page, key, "phone")
    fits(page, "homepage without scripts")
    require(not page.locator("#choose").is_visible(), "Unusable platform-menu trigger without scripts")
    require(not page.locator(".bar-preview").is_visible(), "Inactive bottom bar configurator without scripts")
    primary = page.locator("#download-now")
    require(primary.get_attribute("href") == "#download", "Missing download fallback")
    primary.press("Enter")
    page.wait_for_url(ORIGIN + "index.html#download")
    check_downloads(page)
    page.goto(ORIGIN + "measurements.html")
    require(page.locator('a.download[download][href$="-preview-source.zip"]').is_visible()
            and page.locator('a[download][href="downloads/bolt-measurements.zip"]').is_visible()
            and not page.locator("#compare").is_visible() and not page.locator("#study").is_visible()
            and not page.locator("#tool-study").is_visible() and not page.locator("#lab").is_visible(),
            "Missing raw measurements or empty chart controls visible without scripts")
    check_checkout(page)


def audited_conditions(views, release):
    """Read only complete local logs. The original two-view page used development builds."""
    import bench_cli

    def records(path):
        return [json.loads(line) for line in path.read_bytes().splitlines()[1:-1]]

    flags = {flag.removeprefix("--"): flag for flag in bench_cli.FLAGS}
    require(flags.keys() <= views.keys(), "Missing CLI command comparisons")
    data = release if views.keys() - flags.keys() else ROOT / "evidence/development/cli"
    path = data / "commands.jsonl"
    header, stats = bench_cli.audit(path)
    commands = records(path)
    for key, flag in flags.items():
        require(views[key]["label"] == flag, f"Wrong CLI flag label for {key}")
        yield key, header["cycles"], ("wall_ns", "maxrss_kib"), stats[flag], [
            r for r in commands if r["flag"] == flag]

    if "read-task" in views:
        import bench_read_task
        path = release / "read-task.jsonl"
        header, stats = bench_read_task.audit(path)
        metrics = ("evidence_ns", "answer_ns", "wall_ns", "maxrss_kib")
        yield "read-task", header["cycles"], metrics, stats, records(path)

    if "edit-task" in views:
        import bench_edit_task
        path = release / "edit-task.jsonl"
        header, stats = bench_edit_task.audit(path)
        metrics = ("result_ns", "edit_ack_ns", "artifact_ns", "wall_ns", "maxrss_kib")
        yield "edit-task", header["cycles"], metrics, stats, records(path)

    if "terminal" in views:
        import bench_first_screen
        path = release / "terminal.jsonl"
        from contextlib import nullcontext
        import revision3_cli
        metrics = ("screen_ns", "first_byte_ns", "wait4_maxrss_kib", "pss_kib")
        memory = release / "pss.jsonl"
        with revision3_cli.controls() if release.parent.name in ("alpha10", "alpha11", "alpha12") else nullcontext():
            header, stats = bench_first_screen.audit(path)
            head, pss = bench_first_screen.audit_pss(memory)
        require(head["binaries"] == header["binaries"] and head["cycles"] == header["cycles"],
                "Mismatched first-screen memory trial")
        # Use the common counterbalanced order to check the separate memory series.
        rows = records(path)
        for row, sample in zip(rows, records(memory), strict=True):
            require(all(row[k] == sample[k] for k in ("arm", "cycle", "kind")), "Misaligned memory sample")
            row["pss_kib"] = sample["pss"]["pss_kib"]
        for arm, series in stats.items():
            series["pss_kib"] = pss[arm]["pss_kib"] if pss[arm]["complete"] else None
        yield "terminal", header["cycles"], metrics, stats, rows


def check_distribution(page, view, metric, stats, samples):
    """Infer the scale from the rendered axis labels and check each observation."""
    key = view["id"]
    unit, divisor = ("ms", 1_000_000) if metric.endswith("_ns") else ("MiB", 1024)
    ticks = page.locator("#axis-ticks span").evaluate_all("""ticks => ticks.map(t =>
        [Number(t.textContent.replaceAll(",", "")), parseFloat(t.style.left)])""")
    first, last = ticks[0], ticks[-1]
    scale = (last[1] - first[1]) / math.log10(last[0] / first[0])

    def matched(x, value):
        expected = first[1] + scale * math.log10(value / divisor / first[0])
        return 0 <= x <= 100 and abs(x - expected) <= 0.0002

    chart = page.locator("#observations li").evaluate_all("""rows => rows.map(row => {
        const visible = key => {
            const el = row.querySelector(key);
            return el?.offsetWidth ? el.innerText : "";
        };
        return {
            tool: row.dataset.tool,
            name: row.querySelector(".tool").firstChild.textContent,
            kind: visible(".screen-kind"),
            artifact: visible(".edit-kind"),
            reason: visible(".unavailable"),
            marks: [...row.querySelectorAll(".observation")].map(line => parseFloat(line.getAttribute("x1"))),
            dots: [".median", ".high"].flatMap(key => row.querySelector(key) ?
                [parseFloat(row.querySelector(key).getAttribute("cx"))] : []),
            values: [...row.querySelectorAll(".percentile")].map(cell => cell.textContent)
        };
    })""")
    names = {"bolt": "NymCode", "codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "pi": "Pi"}
    require({row["tool"]: row["name"] for row in chart} == names and len(chart) == len(names),
            "Unexpected CLI identity or duplicate series")
    for row in chart:
        tool = row["tool"]
        label = f"{tool} {key} {metric}"
        trials = samples.get(tool, [])
        if key == "terminal":
            kinds = {"editor": "Editor", "sign-in": "Sign-in", "network-blocked": "Offline warning"}
            require(row["kind"] == kinds[trials[0]["kind"]], f"Wrong or hidden screen type for {label}")
        if key == "edit-task":
            delivery = "" if not trials else ("Private patch" if tool == "bolt" else "Temporary file")
            require(row["artifact"] == delivery, f"Mislabelled edit destination for {label}")
        observed = stats.get(tool, {}).get(metric)
        if observed is None:
            require(row["reason"] and not (row["marks"] or row["dots"] or row["values"]),
                    f"Missing reason or spurious reading for {label}")
            continue
        require(not row["reason"] and len(row["marks"]) == len(trials) == view["rounds"]
                and all(matched(x, r[metric]) for x, r in zip(row["marks"], trials)),
                f"Missing, misplaced or reordered observations in {label}")
        for i, rank in enumerate(("p50", "p95")):
            expected = observed[rank]
            shown, text, suffix = row["values"][i].split()
            require(shown == ("Median", "p95")[i] and suffix == unit and matched(row["dots"][i], expected)
                    and abs(float(text.replace(",", "")) - expected / divisor) < 0.000501,
                    f"Incorrect {rank} label, value or marker for {label}")


def check_measurement_link(page, fragment, *targets):
    menu = page.locator(".menu-toggle")
    mobile = menu.is_visible()
    if mobile:
        menu.press("Enter")
    page.locator(f'#nav a[href="#{fragment}"]').press("Enter")
    page.wait_for_url(ORIGIN + "measurements.html#" + fragment)
    if mobile:
        require(not page.locator("#nav").is_visible(), f"Selecting #{fragment} left navigation open")
    for selector in targets:
        require(page.locator(selector).evaluate("""el => {
            const box = el.getBoundingClientRect();
            return box.height > 0 && box.top >= document.querySelector(".site-header").getBoundingClientRect().bottom
                && box.bottom <= innerHeight;
        }"""), f"#{fragment} concealed {selector} at {page.viewport_size['width']}px")


def check_comparison(page):
    check_measurement_link(page, "compare", ".intro .study", "#commands")
    page.locator('.comparison-note summary').click()
    picker = page.get_by_role("combobox", name="Study", exact=True)
    require(picker.is_visible() and picker.input_value() == "0", "Current study must be selected initially")
    studies = (("alpha12", "previewCli.commands"), ("alpha11", "alpha11Cli.commands"), ("alpha10", "alpha10Cli.commands"), ("alpha9", "releaseCli.commands"),
               ("alpha8", "currentTimings.commands"), ("alpha7", "timings.commands"))
    require(picker.locator("option").count() == len(studies), "Wrong CLI study count")
    for index, (release, dataset) in enumerate(studies):
        if index:
            picker.press("ArrowDown")
        folder = ROOT / "evidence" / release
        with (folder/"cli/commands.jsonl").open("rb") as source:
            version = json.loads(next(source))["binaries"]["bolt"]["version"].removeprefix("bh ")
        with (folder/"platforms/builds.jsonl").open("rb") as source:
            revision = json.loads(next(source))["revision"][:7]
        label = f"NymCode {version} · {revision}"
        require(picker.locator("option:checked").text_content() == label
                and label in page.locator("#quantity").text_content(), "Wrong or unannounced CLI study")
        require(page.locator("#tool-study").input_value() == "0", "CLI selection changed the tool study")
        mcp = page.locator("#mcp-note")
        require(mcp.is_visible() == (release == "alpha9")
                and (release == "alpha9" or not mcp.text_content()), "MCP result crossed studies")
        if release == "alpha9":
            require("shop/pricing.py:7" in mcp.inner_text() and "registration only" in mcp.inner_text(),
                    "Missing citation or Antigravity limitation")
        check_study(page, {v["id"]: v for v in page.evaluate(dataset)}, folder / "cli")
    page.locator('#commands button[value="edit-task"]').click()
    page.locator('#metrics button[value="artifact_ns"]').click()
    picker.press("Home")
    require(picker.input_value() == "0" and page.locator("#compare").get_attribute("data-workload") == "edit-task"
            and page.locator('#metrics button[aria-pressed="true"]').get_attribute("value") == "artifact_ns",
            "Changing study lost the selected workload or metric")
    page.locator('.comparison-note summary').click()


def check_study(page, views, release):
    checked = set()
    for key, rounds, metrics, stats, rows in audited_conditions(views, release):
        view = views[key]
        checked.add(key)
        command = page.locator(f'#commands button[value="{key}"]')
        command.click()
        label = command.get_attribute("aria-label") or command.inner_text()
        expected = {"help": "Help", "version": "Version"}.get(key, view["label"])
        require(command.get_attribute("aria-pressed") == "true" and label == expected
                and view["rounds"] == rounds, f"Incorrect comparison or sample count for {key}")
        if key == "edit-task":
            require("No inference" in page.locator("#profile").inner_text()
                    and page.locator('[data-method="edit-task"]').is_visible(), "Missing edit scope or profile")
            command.press("ArrowLeft")
            page.locator('#commands [aria-pressed="true"]').press("ArrowRight")
            require(command.get_attribute("aria-pressed") == "true", "Keyboard could not reselect Edit a file")
        viewport = page.viewport_size
        # Check both sides of the narrowest phone layout, and the point where
        # the two rows of controls return to a single row on larger screens.
        widths = (365, 366, 426, 1111, viewport["width"]) if key in ("edit-task", "terminal") else (viewport["width"],)
        for width in widths:
            if width != page.viewport_size["width"]:
                page.set_viewport_size({**viewport, "width": width})
            require(page.locator(".comparison-controls .segment").evaluate_all(
                "groups => groups.every(group => group.scrollWidth <= group.clientWidth + 1)"),
                f"Clipped comparison controls for {key} at {width}px")
        require(page.locator("#metrics button").evaluate_all("buttons => buttons.map(b => b.value)") == list(metrics),
                f"Unexpected metrics for {key}")
        samples = {tool: [r for r in rows if r["arm"] == tool and r["cycle"]] for tool in stats}
        outputs = page.locator("#versions li").all_inner_texts()
        require(len(outputs) == len(view["tools"]), "Missing version or output record")
        for tool in view["tools"]:
            if "detail" in tool:
                output = tool["detail"]
            else:
                row = samples[tool["id"]][0]
                output = f'{row["output_bytes"]:,} bytes · {row["stream"]}'
            require(any(tool["name"] in line and tool["version"] in line and output in line for line in outputs),
                    f"Wrong build details for {key}")
        for index, metric in enumerate(metrics):
            button = page.locator(f'#metrics button[value="{metric}"]')
            if index:
                page.locator('#metrics button[aria-pressed="true"]').press("ArrowRight")
            else:
                button.click()
            require(button.get_attribute("aria-pressed") == "true", f"Could not select {metric}")
            fits(page, f"{key} {metric}")
            check_distribution(page, view, metric, stats, samples)
    require(checked == views.keys(), "A comparison has no independent checks")


def lab_rows(folder, kind, size, file):
    """Derive displayed rows independently of the generated chart data."""
    from decimal import Decimal, ROUND_HALF_UP

    if kind == "terminal":
        path = folder / ("interactive/welcome.jsonl" if folder.name in ("alpha10", "alpha11", "alpha12") else "terminal/start.jsonl")
        keys, timing = ("trial", "control"), "start_ns"
    else:
        path = folder / "files" / (file + ".jsonl")
        keys = ("group", "codex4", "rg4") if kind == "search" else ("bolt", "codex", "sed")
        if folder.name in ("alpha10", "alpha11", "alpha12") and kind == "search" and size == "tree":
            keys += ("parallel",)
        timing = "ns"
    entries = [json.loads(line) for line in path.read_bytes().splitlines()][1:-1]
    rows = []
    for key in keys:
        ns = sorted(r[timing] for r in entries if r["arm"] == key
                    and (r["cycle"] and r["form"] == size if kind == "terminal" else r["trial"]))
        require(len(ns) == 100, f"Missing {kind} records for {key}")
        # Match JS toFixed on the binary floating-point division, including exact ties.
        rows.extend(str(Decimal(ns[i] / 1e6).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) + " ms"
                    for i in (49, 94))
    return rows


def paired_wins(file, arm, rival):
    """Join by actual trial id, independently of display or randomized execution order."""
    runs = {arm: {}, rival: {}}
    for line in file.read_bytes().splitlines()[1:-1]:
        row = json.loads(line)
        series = runs.get(row["arm"])
        trial = row["trial"]
        if series is not None and trial != 0:
            require(type(trial) is int and trial not in series and type(row["ns"]) is int and row["ns"] > 0,
                    "Malformed paired observation")
            series[trial] = row["ns"]
    require(runs[arm].keys() == runs[rival].keys() == set(range(1, 101)), "Missing paired trial")
    return sum(value < runs[rival][trial] for trial, value in runs[arm].items())


def check_lab(page):
    check_measurement_link(page, "lab", "#tools-title", ".tools-heading .study")
    picker = page.get_by_role("combobox", name="Tool study", exact=True)
    releases = ("alpha12", "alpha11", "alpha10", "alpha9", "alpha8", "alpha7")
    require(picker.input_value() == "0" and picker.locator("option").count() == len(releases),
            "Expected the preview and four historical tool studies")
    selected = page.locator("#study option:checked").text_content()
    reader = page.locator("#inspect")
    searches = (("large", "32768-1"), ("medium", "8192-1"), ("small", "128-1"),
                ("flat", "4096-1"), ("folder", "4096-1024"), ("tree", "4096-8192"))
    tasks = [("terminal", name, None) for name in ("bh", "chat", "tui")]
    tasks.extend(("search", size, "find-" + file) for size, file in searches)
    tasks.append(("read", None, "excerpts"))
    for index, release in enumerate(releases):
        if index:
            picker.press("ArrowDown")
        folder = ROOT / "evidence" / release
        with (folder / "platforms/builds.jsonl").open("rb") as src:
            revision = json.loads(next(src))["revision"][:7]
        label = picker.locator("option:checked").text_content()
        require(picker.input_value() == str(index) and revision in label
                and label == page.locator("#study option").nth(index).text_content()
                and selected == page.locator("#study option:checked").text_content()
                and selected in page.locator("#quantity").text_content(), "Tool selector changed the CLI comparison")
        for kind, size, file in tasks:
            page.locator(f'button[data-kind="{kind}"]').click()
            if size:
                page.locator("#condition").select_option(size)
            if kind == "terminal":
                expected = {"bh": "Default", "chat": "Chat", "tui": "Terminal"}
                require(page.locator("#condition option:checked").text_content() == expected[size],
                        f"Wrong terminal name for {size}")
            detail = page.locator("#detail").text_content()
            require(page.locator("#rows td").all_text_contents() == lab_rows(folder, kind, size, file)
                    and revision in detail, f"Inconsistent {release} {size} study")
            concurrent = release in ("alpha10", "alpha11", "alpha12") and size == "tree"
            require(("three-reader" in detail) == concurrent, "Concurrent reading crossed study boundaries")
            if kind != "terminal":
                source = folder / "files" / (file + ".jsonl")
                arm, rival = ("group", "codex4") if kind == "search" else ("bolt", "codex")
                wins = paired_wins(source, arm, rival)
                subject = "NymCode’s default" if concurrent else "NymCode"
                require(page.locator("#scope").text_content()
                        == f"{subject} finished ahead of Codex in {wins} of 100 pairs",
                        f"Wrong default pair count in {release} {size}")
            if concurrent:
                wins = paired_wins(source, "parallel", "codex4")
                require(f"optional three-reader search beat Codex in {wins} of 100 pairs." in detail
                        and page.locator("#trace polyline").count() == 4,
                        "Default and optional results were mixed")
            if release in ("alpha9", "alpha10", "alpha11", "alpha12") and kind == "read":
                records = (folder / "files/read-peak.jsonl").read_bytes().splitlines()[1:-1]
                rss = sorted(r["maxrss_kib"] for r in map(json.loads, records) if r["trial"] and r["arm"] == "bolt")
                require(len(rss) == 100 and f"{rss[49]:,} KiB at the median and {rss[94]:,} KiB at p95" in detail,
                        "Wrong peak RSS or switched memory observations")
            else:
                require("peak RSS" not in detail, "Read memory crossed study or task")
            if size in ("tui", "tree", None):
                for percentile in (95, 50):
                    page.locator(f'button[data-stat="{percentile}"]').click()
                    shown = page.locator('#rows tr:first-child [aria-current="true"]').inner_text()
                    require(shown == page.locator("#central").inner_text() + " ms", f"Stale table for {kind}")
                for key, number in (("ArrowRight", 2), ("End", 100)):
                    reader.press(key)
                    message = reader.get_attribute("aria-valuetext")
                    require(message.startswith(f"Run {number} · NymCode ") and page.locator("#hover").inner_text() == message,
                            f"Keyboard inspection failed for {kind}")
            fits(page, f"lab {kind}")
    page.locator('button[data-kind="search"]').click()
    page.locator("#condition").select_option("tree")
    page.locator('button[data-stat="95"]').click()
    reader.press("End")
    picker.press("Home")
    require(picker.input_value() == page.locator("#study").input_value() == "0"
            and page.locator("#condition").input_value() == "tree"
            and page.locator('[data-stat="95"]').get_attribute("aria-pressed") == "true"
            and reader.input_value() == "100", "Lost the selected launch, metric or run on a study change")


def check_interactions(page):
    check_home(page)
    page.set_viewport_size({"width": 320, "height": 810})
    home_stats = page.locator("#speed .figures b").all_text_contents()
    page.locator('a[href="measurements.html#prompt"]').press("Enter")
    page.wait_for_url(ORIGIN + "measurements.html#prompt")
    page.evaluate("document.fonts.ready")
    require(page.locator("#prompt-title").evaluate("""el => {
        const box = el.getBoundingClientRect();
        return box.top >= document.querySelector(".site-header").getBoundingClientRect().bottom
            && box.bottom <= innerHeight;
    }"""), "First-prompt link missed the heading")
    medians = page.locator("#prompt td[data-prompt]:first-of-type").all_text_contents()
    require(len(medians) == 2 and medians == home_stats,
            "First-prompt medians differ across pages")
    for selector, study in (("#previous10-prompt", "alpha.10"), ("#previous9-prompt", "alpha.9"), ("#previous-prompt", "alpha.8")):
        disclosure = page.locator(selector + " summary")
        disclosure.press("Enter")
        require(page.locator(selector + " table").is_visible()
                and study in disclosure.inner_text(), f"Missing {study} prompt table")
        fits(page, "expanded prompt history")
        disclosure.press("Enter")
    page.go_back()
    page.set_viewport_size({"width": 390, "height": 850})
    page.locator(".menu-toggle").press("Enter")
    first = page.locator("#nav a").first
    require(first.evaluate("el => document.activeElement === el"), "Menu did not receive keyboard focus")
    first.press("Escape")
    require(not first.is_visible(), "Menu did not close")
    page.locator(".menu-toggle").click()
    page.locator('#nav a[href="measurements.html"]').click()
    page.wait_for_url(ORIGIN + "measurements.html")
    page.evaluate("document.fonts.ready")
    page.set_viewport_size({"width": 320, "height": 810})
    check_comparison(page)
    check_lab(page)
    for width in (320, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 810})
        check_measurement_link(page, "compare", ".intro .study", "#commands")
        check_measurement_link(page, "lab", "#tools-title", ".tools-heading .study")
        check_measurement_link(page, "method", "#method h2")
        fits(page, f"measurements {width}")
    page.locator('.header-inner a[href="index.html#download"]').click()
    page.wait_for_url(ORIGIN + "index.html#download")
    check_downloads(page)


def check_checkout(page):
    import checkout_story as story

    page.goto(ORIGIN + "index.html#demo", timeout=15000)
    page.locator('#demo a[href="checkout.html"]').click()
    page.wait_for_url(ORIGIN + "checkout.html")
    require(page.locator("#free").is_checked() and
            page.locator(".alternate .total .free").is_visible() and
            page.locator(".alternate .total .free").inner_text() == "−4,999",
            "Wrong initial checkout example")
    page.locator("#free").press("ArrowRight")
    require(page.locator("#empty").is_checked() and
            page.locator(".alternate .total .empty").is_visible() and
            page.locator(".alternate .total .empty").inner_text() == "−27" and
            not page.locator(".alternate .total .free").is_visible(),
            "Could not switch checkout by keyboard")
    for selector, path in (("alternate", story.pricing.ALTERNATE), ("checkout", story.pricing.DELIVERY)):
        from html import unescape
        panel = page.locator(f"#patches .{selector}")
        panel.locator("summary").click()
        require(panel.locator("pre code").inner_text() == unescape(story.changes(path)),
                "Displayed checkout diff changed")
    page.locator("#cases summary").click()
    require(page.locator("#cases tbody tr").count() == 18 and
            page.locator("#cases .miss").all_text_contents() == ["−27", "−4,999"],
            "Missing or different checkout totals")
    for width in (320, 390, 768, 1024, 1440):
        page.set_viewport_size(dict(width=width, height=884))
        fits(page, f"Checkout comparison at {width}px")
    page.locator('footer a[href="index.html#demo"]').click()
    page.wait_for_url(ORIGIN + "index.html#demo")


def check_journey(browser, executable, serve, captures, software, issues):
    """Test both render paths on the bundled pictures with network disabled."""
    args = ["--disable-background-networking"]
    if software:
        args.append("--disable-webgl")
    instance = browser.chromium.launch(executable_path=executable, headless=True, args=args)
    context = instance.new_context(service_workers="block", reduced_motion="no-preference")
    context.route("**/*", serve)
    page = context.new_page()
    page.set_default_timeout(10000)
    page.on("pageerror", lambda error: issues.append(str(error)))
    page.on("console", lambda msg: issues.append(msg.text) if msg.type == "error" else None)
    page.add_init_script("""
      const schedule = requestAnimationFrame;
      window.framesDrawn = 0;
      window.requestAnimationFrame = fn => schedule(time => { window.framesDrawn++; fn(time); });
      window.realFrame = () => new Promise(resolve => schedule(resolve));
    """)
    kind = "software" if software else "gpu"
    for width,height in [(1440, 900), (390, 844), (1024, 768)]:
        page.set_viewport_size(dict(width=width,height=height))
        page.goto(ORIGIN+"index.html")
        page.evaluate("document.fonts.ready")
        page.locator(".journey img").evaluate("e => e.decode()")
        hero = page.locator(".hero")
        canvas = hero.locator("canvas")
        require(not canvas.count(), "Renderer allocated at rest")
        bounds = page.locator(".journey").bounding_box()
        title = page.locator("#headline").bounding_box()
        buttons = page.locator(".hero-actions").bounding_box()
        require(bounds and title and buttons, "Missing hero layers")
        if captures:
            captures.mkdir(parents=True,exist_ok=True)
            hero.screenshot(path=captures/f"{kind}-{width}-rest.png")
        for tag,x,y in [("left",.05,.29),("right",.92,.64)]:
            page.mouse.move(width*x,height*y)
            canvas.wait_for()
            # Wait for quiescence on the real frame clock without choosing a
            # particular graphics processor's frame time.
            elapsed = page.evaluate("""async () => {
              const start = performance.now();
              let previous = -1, same = 0;
              while (same < 4) {
                await realFrame();
                same = previous === framesDrawn ? same+1 : 0;
                previous = framesDrawn;
                if (performance.now()-start>6500) throw Error("Renderer did not settle");
              }
              return Math.round(performance.now()-start);
            }""")
            observed = canvas.evaluate("""e => e.getContext("2d") ? "software" : "gpu" """)
            require(observed==kind, f"Expected {kind}, got {observed}")
            require(page.locator("#headline").bounding_box()==title and
                    page.locator(".hero-actions").bounding_box()==buttons,
                    "The camera moved the controls")
            if captures:
                hero.screenshot(path=captures/f"{kind}-{width}-{tag}.png")
            print(f"{kind} {width} {tag} settled in {elapsed} ms.")
        page.emulate_media(reduced_motion="reduce")
        canvas.wait_for(state="detached")
        page.mouse.move(width*.4,height*.6)
        page.evaluate("realFrame()")
        require(not canvas.count(), "Motion active despite reduced motion")
        page.emulate_media(reduced_motion="no-preference")
    context.close()
    instance.close()


def browser_checks(executable, journey=False, captures=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("--browser needs Python Playwright and Chromium") from None
    issues = []

    def serve(route):
        url = route.request.url
        path = (SITE/unquote(urlsplit(url).path).lstrip("/")).resolve()
        if url.startswith(ORIGIN) and path.is_relative_to(SITE) and path.is_file():
            route.fulfill(path=path)
        else:
            issues.append(f"Blocked unexpected request: {url}")
            route.abort()

    with sync_playwright() as browser:
        if journey:
            for software in (False, True):
                check_journey(browser, executable, serve, captures, software, issues)
            require(not issues, "\n".join(issues))
            return
        instance = browser.chromium.launch(executable_path=executable, headless=True,
                                           args=["--disable-webgl", "--disable-background-networking"])
        context = instance.new_context(service_workers="block", reduced_motion="reduce")
        context.route("**/*", serve)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.set_default_navigation_timeout(15000)
        page.on("pageerror", lambda error: issues.append(str(error)))
        page.on("console", lambda msg: issues.append(msg.text) if msg.type == "error" else None)
        check_gallery(page)
        check_interactions(page)
        check_checkout(page)
        check_bedrock(page)
        check_accessibility(page)
        check_platforms(context)
        context.close()

        plain = instance.new_context(java_script_enabled=False, service_workers="block")
        plain.route("**/*", serve)
        page = plain.new_page()
        page.set_default_timeout(8000)
        page.set_default_navigation_timeout(15000)
        check_plain(page)
        plain.close()
        instance.close()
    require(not issues, "\n".join(issues))
    print("Passed isolated Chromium checks for terminal screenshots, three agent examples, benchmark charts, keyboard, forced colors, 7 platform hints and 19 layouts.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-downloads", action="store_true", help="Require all archives and verify SHA-256")
    parser.add_argument("--browser", action="store_true", help="Run isolated, offline Chromium checks in Playwright")
    parser.add_argument("--chromium", default=shutil.which("chromium"), help="Path to an installed Chromium")
    parser.add_argument("--capture-binary", type=Path, help="Check the terminal capture SHA-256 against this executable")
    parser.add_argument("--journey", action="store_true", help="Exercise WebGL and software hero cameras in offline Chromium")
    parser.add_argument("--captures", type=Path, help="Save the rendered hero poses during --journey")
    args = parser.parse_args()
    static_checks(args.require_downloads, args.capture_binary)
    if args.browser:
        browser_checks(args.chromium)
    if args.journey:
        browser_checks(args.chromium, True, args.captures)


if __name__ == "__main__":
    main()

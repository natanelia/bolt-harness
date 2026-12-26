#!/usr/bin/env python3
"""Offline website checks. Playwright is optional. Never run project code or download packages."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import shlex
import shutil
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "website"
LANES = ROOT / "tests/fixtures/lanes"
PAGES = ("index.html", "measurements.html", "checkout.html")
VARIANTS = ("clear", "mutate", "correct")


def require(condition, message):
    if not condition:
        raise SystemExit(message)


class Markup(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.ids = set()
        self.links = []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if "id" in attrs:
            require(attrs["id"] not in self.ids, f"Duplicate id in {self.path}: {attrs['id']}")
            self.ids.add(attrs["id"])
        for key in ("src", "href"):
            if key in attrs:
                self.links.append((tag, attrs[key]))
        for key in ("aria-controls", "aria-labelledby", "aria-describedby"):
            for target in attrs.get(key, "").split():
                self.links.append((tag, "#" + target))


def downloads(names, required):
    version = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT/"Cargo.toml").read_text(), re.M)[1]
    artifacts = ("linux-x86_64.tar.gz", "linux-arm64.tar.gz", "macos-universal.tar.gz",
                 "windows-x86_64.zip", "windows-arm64.zip", "source.zip", "linux-guest.tar.gz")
    expected = {f"Bolt-{version}-preview-{name}" for name in artifacts}
    expected.update(("bolt-measurements.zip", "SHA256SUMS"))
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
    for name in sorted(names - {"SHA256SUMS"}):
        digest = hashlib.sha256()
        with (folder/name).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        require(sums.get(name) == digest.hexdigest(), f"Missing or wrong SHA-256 for {name}")
    print(f"Matched {len(names)-1} staged downloads to SHA256SUMS.")


def check_extension(command):
    parts = shlex.split(command.replace("\\\n", ""))
    require(parts == ["./bh", "code", "--base", "examples/checkout", "--read", "shop/pricing.py",
                      "--extension", "examples/addons/source.json", "--call", "source.definition",
                      "--input", '{"query":"def invoice_total"}'], "Unexpected named extension command")


def static_checks(require_downloads):
    pages = {name: Markup(SITE/name) for name in PAGES}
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
    home = (SITE/"index.html").read_text(encoding="utf-8")
    command, = re.findall(r'<code id="example-extensions">([^<]+)</code>', home)
    check_extension(command)
    guide = (ROOT / "docs/QUICKSTART.md").read_text(encoding="utf-8")
    require("<code>docs/QUICKSTART.md</code>" in home and "Windows PowerShell" in guide
            and r".\bh.exe --% code" in guide and r".\integrations\mcp\checkout.py" in guide,
            "Windows readers need the packaged PowerShell examples for extensions and MCP")
    demo = (SITE/"bolt.js").read_text(encoding="utf-8")
    for variant in VARIANTS:
        patch = (LANES/(variant + ".patch")).read_text(encoding="utf-8")
        require(patch in demo, f"Demo patch diverged from {variant}.patch")
    print("Checked three pages, local assets, anchors and bundled diffs.")
    downloads(files, require_downloads)


# All routes are intercepted. No web server, signed-in session or OS clipboard.
ORIGIN = "https://bolt.invalid/"
CLIPBOARD = """
window.testClipboard = {text: null, denied: false};
Object.defineProperty(navigator, 'clipboard', {value: {
  writeText: async text => {
    if (testClipboard.denied) throw new Error('clipboard unavailable');
    testClipboard.text = text;
  }
}});
"""


def fits(page, label):
    size = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    require(size <= 0, f"Horizontal overflow of {size}px at {label}")


def copied(page, target):
    page.evaluate("testClipboard.text = null")
    page.locator(f'[data-copy="{target}"]').click()
    return page.evaluate("testClipboard.text")


def check_demo(page):
    page.locator('.hero a[href="#demo"]').click()
    page.locator(".checks summary").click()
    cases = json.loads((LANES/"acceptance.json").read_text())["cases"]
    require(len(cases) == 6, "The example requires six checks")
    fixtures = [[*case["args"], case["after"]] for case in cases]
    require(page.evaluate("examples.map(e => [e.links, e.removed, e.expected])") == fixtures,
            "Browser examples diverged from acceptance.json")
    # Clear returns no links. The in-place version also changes its input
    # whenever the contract asks for a different result.
    passes = {
        "clear": [not case["after"] for case in cases],
        "mutate": [case["args"][0] == case["after"] for case in cases],
        "correct": [True] * len(cases),
    }
    for choice in VARIANTS:
        page.locator(".variants input:checked").press("ArrowRight")
        require(page.locator("#workspace").get_attribute("data-variant") == choice, "Patch selection failed")
        rows = page.locator("#cases tr td:first-of-type").all_text_contents()
        require(rows == ["Pass" if ok else "Fail" for ok in passes[choice]], f"Wrong checks for {choice}")
        count = sum(passes[choice])
        status = "Verified" if count == len(cases) else "Rejected"
        require(page.locator("#verdict span").inner_text() == f"{status} · {count} of 6 passed",
                f"Wrong verdict for {choice}")
        patch = (LANES/(choice + ".patch")).read_text(encoding="utf-8")
        additions = [line for line in patch.splitlines() if line.startswith("+ ")]
        require(page.locator("#added").text_content().splitlines() == additions, f"Wrong diff for {choice}")
        require(copied(page, "patch") == patch, f"Wrong patch copied for {choice}")
        command = copied(page, "replay")
        require(command == page.locator("#replay").text_content() and
                f"--patch tests/fixtures/lanes/{choice}.patch " in command, f"Wrong replay for {choice}")
    page.locator('.checks a[href="#guest"]').click()
    require(page.locator("#guest").evaluate("el => el.open"), "Guest instructions did not open")


def check_tool_examples(page):
    """Check the bundled inputs directly. Do not run commands copied from a web page."""
    page.locator('#nav a[href="#tools"]').click()
    page.locator(".tool-run summary").click()
    support = ROOT / "integrations/addons"
    checkout = ROOT / "examples/checkout/shop"
    pricing = (checkout/"pricing.py").read_text().splitlines()
    fee = (checkout/"shipping.py").read_text().splitlines()
    rule = page.locator(".ticket p").text_content().strip("“”")
    require(rule in (support/"handbook.py").read_text(), "The MCP handbook rule has changed")
    require(page.locator(".source-pair code").all_text_contents() == [pricing[6].strip(), fee[6].strip()],
            "Code Mode snippets differ from the checkout")
    require(page.locator(".definition > code").text_content() == pricing[3], "Wrong extension result")
    skill = (support/"review-pricing/SKILL.md").read_bytes()
    digest = hashlib.sha256()
    for item in (b"bolt.skill/1", skill):
        digest.update(len(item).to_bytes(8, "little"))
        digest.update(item)
    require(all(line.encode() in skill for line in page.locator(".skill-note p").all_text_contents())
            and page.locator(".skill-note small").text_content() == f"{len(skill)} bytes · {digest.hexdigest()[:12]}",
            "Skill preview differs from review-pricing")
    for index, (name, expected) in enumerate((
            ("mcp", "python3 -IS integrations/addons/handbook.py ./bh"),
            ("code", './bh code --base examples/checkout'),
            ("extensions", "--extension examples/addons/source.json"),
            ("skills", "--skill integrations/addons/review-pricing/SKILL.md"))):
        if index:
            page.locator(".tool-picker input:checked").press("ArrowRight")
        require(page.locator(".tool-story:visible").get_attribute("data-example") == name,
                f"Keyboard failed to select {name}")
        target = f"example-{name}"
        command = copied(page, target)
        if name == "extensions":
            check_extension(command)
        require(expected in command and page.locator(f"#{target}").text_content() == command,
                f"Wrong copied command for {name}")
    page.locator(".tool-run summary").click()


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
        header, stats = bench_first_screen.audit(path)
        metrics = ("screen_ns", "first_byte_ns", "wait4_maxrss_kib", "pss_kib")
        memory = release / "pss.jsonl"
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
    names = {"bolt": "Bolt", "codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "pi": "Pi"}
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
    studies = (("alpha9", "releaseCli.commands"), ("alpha8", "currentTimings.commands"), ("alpha7", "timings.commands"))
    require(picker.locator("option").count() == len(studies), "Wrong CLI study count")
    for index, (release, dataset) in enumerate(studies):
        if index:
            picker.press("ArrowDown")
        folder = ROOT / "evidence" / release
        with (folder/"cli/commands.jsonl").open("rb") as source:
            version = json.loads(next(source))["binaries"]["bolt"]["version"].removeprefix("bh ")
        with (folder/"platforms/builds.jsonl").open("rb") as source:
            revision = json.loads(next(source))["revision"][:7]
        label = f"Bolt {version} · {revision}"
        require(picker.locator("option:checked").text_content() == label
                and label in page.locator("#quantity").text_content(), "Wrong or unannounced CLI study")
        require(page.locator("#tool-study").input_value() == "0", "CLI selection changed the tool study")
        mcp = page.locator("#mcp-note")
        require(mcp.is_visible() == (index == 0)
                and (not index or not mcp.text_content()), "MCP result crossed studies")
        if not index:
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
        require(command.get_attribute("aria-pressed") == "true" and label == view["label"]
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
        path = folder / "terminal/start.jsonl"
        keys, timing = ("trial", "control"), "start_ns"
    else:
        path = folder / "files" / (file + ".jsonl")
        keys = ("group", "codex4", "rg4") if kind == "search" else ("bolt", "codex", "sed")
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


def check_lab(page):
    check_measurement_link(page, "lab", "#tools-title", ".tools-heading .study")
    picker = page.get_by_role("combobox", name="Tool study", exact=True)
    releases = ("alpha9", "alpha8", "alpha7")
    require(picker.input_value() == "0" and picker.locator("option").count() == len(releases),
            "Expected the release and both historical tool studies")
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
            detail = page.locator("#detail").text_content()
            require(page.locator("#rows td").all_text_contents() == lab_rows(folder, kind, size, file)
                    and revision in detail, f"Inconsistent {release} {size} study")
            if index == 0 and kind == "read":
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
                    require(message.startswith(f"Run {number} · Bolt ") and page.locator("#hover").inner_text() == message,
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


def check_sessions(page):
    disclosure = page.locator("#sessions summary")
    disclosure.press("Enter")
    text = page.locator("#sessions .answer")
    require(text.is_visible() and all(command in text.inner_text() for command in
            ("bh chat --session new", "bh sessions", "/sessions", "50 most recent", "bh chat --session ID")),
            "Missing session navigation or history scope")
    disclosure.press("Enter")
    require(not text.is_visible(), "Session instructions stayed open")


def check_interactions(page):
    trigger = page.locator('.header-actions a[href="#download"]')
    trigger.press("Enter")
    require(page.locator("dialog.picker").is_visible(), "Keyboard could not open downloads")
    page.keyboard.press("Escape")
    require(trigger.evaluate("el => document.activeElement === el"), "Lost download trigger focus")
    check_demo(page)
    check_tool_examples(page)
    check_sessions(page)
    for platform, prefix in (("windows", ".\\bh.exe"), ("unix", "./bh")):
        page.locator(f'.shells input[value="{platform}"] + span').click()
        for key, args in (("doctor", " doctor"), ("read", " read graph.py --base tests/fixtures/lanes --lines 4-7"),
                          ("start", " chat --base tests/fixtures/lanes --read graph.py")):
            require(copied(page, key) == prefix + args, f"Wrong command for {platform} {key}")
    page.evaluate("testClipboard.denied = true")
    page.locator('[data-copy="doctor"]').click()
    field = page.locator("#copy-manually textarea")
    require(field.is_visible() and field.input_value() == "./bh doctor", "Missing manual copy fallback")
    page.keyboard.press("Escape")

    for width in (320, 390, 768, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 850})
        fits(page, f"homepage {width}")
        require(page.locator("h1").evaluate("el => el.scrollWidth <= el.clientWidth + 1"),
                f"Clipped headline at {width}")
        trigger.click()
        dialog = page.locator("dialog.picker")
        require(dialog.is_visible() and dialog.evaluate("el => el.scrollWidth <= el.clientWidth"),
                f"Unusable downloads at {width}")
        page.keyboard.press("Escape")

    page.set_viewport_size({"width": 320, "height": 810})
    home_stats = page.locator(".metric .value").all_text_contents()
    page.locator('a[href="measurements.html#prompt"]').press("Enter")
    page.wait_for_url(ORIGIN + "measurements.html#prompt")
    page.evaluate("document.fonts.ready")
    require(page.locator("#prompt-title").evaluate("""el => {
        const box = el.getBoundingClientRect();
        return box.top >= document.querySelector(".site-header").getBoundingClientRect().bottom
            && box.bottom <= innerHeight;
    }"""), "First-prompt link missed the heading")
    medians = page.locator("#prompt td[data-prompt]:first-of-type").all_text_contents()
    require(len(medians) == 2 and [s.replace(" ", "") for s in medians] == home_stats,
            "First-prompt medians differ across pages")
    disclosure = page.locator("#previous-prompt summary")
    disclosure.press("Enter")
    require(page.locator("#previous-prompt table").is_visible()
            and "alpha.8" in disclosure.inner_text(), "Missing alpha.8 prompt table")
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
    page.locator("dialog.picker").wait_for(state="visible")
    page.locator('#download a[href="#quickstart"]').click()
    page.wait_for_url(ORIGIN + "index.html#quickstart")
    require(not page.locator("dialog.picker").is_visible(), "Quickstart left the modal open")


def check_checkout(page):
    import checkout_story as story

    page.goto(ORIGIN + "index.html#tools", timeout=15000)
    page.locator('a[href="checkout.html"]').click()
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


def browser_checks(executable):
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
        instance = browser.chromium.launch(executable_path=executable, headless=True,
                                           args=["--disable-webgl", "--disable-background-networking"])
        context = instance.new_context(service_workers="block", reduced_motion="reduce")
        context.add_init_script(CLIPBOARD)
        context.route("**/*", serve)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.set_default_navigation_timeout(15000)
        page.on("pageerror", lambda error: issues.append(str(error)))
        page.on("console", lambda msg: issues.append(msg.text) if msg.type == "error" else None)
        page.goto(ORIGIN + "index.html")
        page.evaluate("document.fonts.ready")
        check_interactions(page)
        check_checkout(page)
        context.close()

        plain = instance.new_context(java_script_enabled=False, service_workers="block")
        plain.route("**/*", serve)
        page = plain.new_page()
        page.goto(ORIGIN + "index.html#download", timeout=15000)
        require(page.locator("#download").is_visible() and page.locator("#download [download]").count() >= 8,
                "Missing no-script downloads")
        page.locator('.tool-picker input[value="extensions"] + span').click()
        page.locator(".tool-run summary").press("Enter")
        command = page.locator("#example-extensions")
        require(command.is_visible(), "Extension command unavailable without scripts")
        check_extension(command.text_content())
        check_sessions(page)
        page.locator('.tool-picker input[value="skills"] + span').click()
        require(page.locator("#story-skills").is_visible() and not page.locator("#story-mcp").is_visible(),
                "Tools unavailable with JavaScript off")
        page.goto(ORIGIN + "measurements.html", timeout=15000)
        require(page.locator('a.download[download][href$="-preview-source.zip"]').is_visible()
                and page.locator('a[download][href="downloads/bolt-measurements.zip"]').is_visible()
                and not page.locator("#compare").is_visible() and not page.locator("#study").is_visible()
                and not page.locator("#tool-study").is_visible() and not page.locator("#lab").is_visible(),
                "Missing raw measurements or empty chart controls visible without scripts")
        check_checkout(page)
        plain.close()
        instance.close()
    require(not issues, "\n".join(issues))
    print("Passed isolated Chromium checks for the demo, benchmark charts, clipboard, keyboard and layout.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-downloads", action="store_true", help="Require all archives and verify SHA-256")
    parser.add_argument("--browser", action="store_true", help="Run isolated, offline Chromium checks in Playwright")
    parser.add_argument("--chromium", default=shutil.which("chromium"), help="Path to an installed Chromium")
    args = parser.parse_args()
    static_checks(args.require_downloads)
    if args.browser:
        browser_checks(args.chromium)


if __name__ == "__main__":
    main()

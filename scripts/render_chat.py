#!/usr/bin/env python3
"""Capture four actual NymCode PTY views with a scripted Unix peer and no network."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import pty
import re
import secrets
import subprocess
import sys
import shutil
import termios
from types import SimpleNamespace
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))  # Also loaded by the isolated fixture interpreter.
import bench_peer as lab
import bench_typing10 as tty
from check_chat_export import type_code
from check_evidence import digest, require
from compare import terminal

VERSION = "5.0.0-alpha.16"
HEIGHT = 32
PRICE = "shop/pricing.py"
SHIP = "shop/shipping.py"
# A short version of examples/checkout with the same $24 cart and $30 voucher.
# The changed lines fit in a real narrow PTY. No project code executes.
SOURCE = {
    PRICE: """from shop.shipping import delivery_fee


def invoice_total(subtotal, voucher):
    fee = delivery_fee(subtotal)
    return max(0, subtotal + fee - voucher)
""",
    SHIP: """FREE_DELIVERY = 5000


def delivery_fee(subtotal):
    if subtotal == 0 or subtotal >= FREE_DELIVERY:
        return 0
    return 550
""",
}
OLD = "max(0, subtotal + fee - voucher)"
NEW = "max(0, subtotal - voucher) + fee"
AFTER = {**SOURCE, PRICE: SOURCE[PRICE].replace(OLD, NEW)}
ASK = "Why does a $30 voucher cover shipping on a $24 cart?"
ANSWER = "Checkout adds the $5.50 shipping fee first.\nThe $30 voucher covers the full $29.50."
FIX = "Apply vouchers to items only."
CHANGE = "The $5.50 shipping fee stays separate."
CITATIONS = [(PRICE, 6), (SHIP, 4)]
TRY = "Try a $6 shipping fee in ../billing."
SIBLING = "../billing/fees.py"
SUMMARY = "The draft raises shipping from $5.50 to $6."
SIBLING_SOURCE = "SHIPPING_CENTS = 550\n"
# The full sibling path is visible on screen. Reserve this descriptive,
# deterministic location exclusively or fail without touching it.
SHOP = Path("/tmp/nymcode-shop")


def private_fee(ctx):
    require(ctx["mode"] == "chat" and ctx["permissions"] == dict(
        live=True, sandboxed=True, private_edits=True, project_edits=False, host_commands=False),
        "Not the sandboxed permission")
    recent = ctx["recent"]
    if not recent:
        return dict(op="inspect", path=SIBLING, start=1, end=0, query="")
    if len(recent) == 1:
        read = recent[0]["result"]
        require(read["text"] == SIBLING_SOURCE and read["copy"] == "folder1/fees.py", "Wrong sibling")
        return dict(op="change", base=ctx["base"], edits=[dict(span=read["span"], old="550", new="600")])
    require(len(recent) == 2 and recent[-1]["result"]["changed"] == ["folder1/fees.py"],
            "No private edit")
    return dict(op="finish", answer=SUMMARY, refs=[])


def decide(ctx):
    """Propose just the fixture's reads, edit and answers through the real tool protocol."""
    if ctx["goal"] == TRY:
        return private_fee(ctx)
    question = ctx["goal"] == ASK
    require(ctx["mode"] == "chat" and ctx["goal"] in (ASK, FIX)
            and [(f["path"], f["editable"]) for f in ctx["files"]] == [(PRICE, True), (SHIP, True)],
            "Unexpected scope or request")
    recent = ctx["recent"]
    ops = [s["op"] for s in recent]
    if not recent:
        return dict(op="inspect", path=PRICE, start=6, end=6, query="")
    if question and ops == ["inspect"]:
        return dict(op="inspect", path=SHIP, start=4, end=7, query="")
    if question and ops == ["inspect", "inspect"]:
        return dict(op="finish", answer=ANSWER, refs=[s["result"]["span"] for s in recent])
    if not question and ops == ["inspect"]:
        return dict(op="change", base=ctx["base"], edits=[
            dict(span=recent[0]["result"]["span"], old=OLD, new=NEW)])
    require(not question and ops[-1:] == ["change"], "Unexpected fixture operation")
    return dict(op="finish", answer=CHANGE, refs=[])


def worker():
    sys.path.insert(0, str(lab.PEER.parent))
    import peer

    def reply(request, _checkpoint):
        ctx = peer.strict_object(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
        return dict(action=decide(ctx), input_tokens=0, output_tokens=0)

    peer.decide_fixture = reply
    require(Path(sys.argv[2]) == Path.cwd() / "server" and os.environ.get("HOME") == str(Path.cwd()),
            "Expected a temporary fixture directory")
    sys.argv[1:] = [sys.argv[2], "--memory-mib", "128", "--fixture"]
    import serve
    serve.main()


@contextmanager
def launch(binary, home, columns, env, *args):
    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (HEIGHT, columns))
        initial = termios.tcgetattr(slave)
        with subprocess.Popen([binary, *args], cwd=home / "checkout", env=env,
                              stdin=slave, stdout=slave, stderr=slave) as child:
            try:
                yield child, master
                require(os.write(master, b"\x04") == 1 and child.wait(timeout=5) == 0
                        and termios.tcgetattr(slave) == initial, "Terminal cleanup failed")
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)


def step(fd, text="", permission=False):
    if text:
        data = text.encode() + b"\r"
        require(os.write(fd, data) == len(data), "Short PTY write")

    def ready(raw):
        if permission:
            return b"then Enter" in raw
        return tty.PASTE in raw and raw.endswith(tty.NEW)

    raw, _, _ = tty.receive(fd, tty.now(), ready, "project chat")
    return raw


def checkout(project, expected):
    files = {p.relative_to(project).as_posix(): p.read_bytes() for p in project.rglob("*") if p.is_file()}
    require(files == {k: v.encode() for k, v in expected.items()}, "Unexpected checkout change")


def receipt(binary, home, journal, saved):
    proc = subprocess.run([binary, "--json", "--state", home / "state", "review", journal.stem],
                          cwd=home / "checkout", env=dict(HOME=str(home), PATH=""),
                          stdin=subprocess.DEVNULL, timeout=5, capture_output=True)
    end = terminal(proc.stdout, journal.stem)[-1]
    result = end["receipt"]
    usage = result["usage"]
    require(not proc.stderr and proc.returncode == end["exit"] == result["exit"] == (5 if saved else 0)
            and end["status"] == result["status"] == ("partial" if saved else "answered")
            and result["answer"] == (CHANGE if saved else ANSWER)
            and result["provider"] == "local" and result["local"]["fixture"] is True
            and result["intent"] == "chat" and result["host_changes"] is saved
            and not result["unresolved_effects"] and result["contract"] is None
            and usage["edits"] == int(saved) and usage["local_requests"] == usage["decisions"] == 3
            and all(usage[k] == 0 for k in ("checks", "guest_attempts", "chatgpt_requests",
                                           "api_key_calls", "codex_invocations", "invalid_actions")),
            "Unexpected chat outcome or external request")
    refs = result["references"]
    require([(r["path"], r["line"]) for r in refs] == ([] if saved else CITATIONS), "Wrong citations")
    for ref in refs:
        data = SOURCE[ref["path"]].encode()
        start = sum(map(len, data.splitlines(True)[:ref["line"] - 1]))
        require(ref["revision"] == result["base"] and ref["from"] == start and ref["to"] == len(data)
                and ref["content"] == digest("bolt.span/1", data[start:]), "Mismatched source reference")
    return dict(status=result["status"], host_changes=result["host_changes"], checks=usage["checks"],
                citations=[f'{r["path"]}:{r["line"]}' for r in refs])


def private_evidence(binary, home, journal):
    proc = subprocess.run([binary, "--json", "--state", home / "state", "review", journal.stem],
                          cwd=home / "checkout", env=dict(HOME=str(home), PATH=""),
                          stdin=subprocess.DEVNULL, timeout=5, capture_output=True)
    events = terminal(proc.stdout, journal.stem)
    result = events[-1]["receipt"]
    usage = result["usage"]
    sandbox = result["sandboxed"]
    require(not proc.stderr and proc.returncode == events[-1]["exit"] == result["exit"] == 5
            and result["status"] == "partial" and result["answer"] == SUMMARY
            and result["provider"] == "local" and result["local"]["fixture"] is True
            and result["intent"] == "chat" and result["host_changes"] is False
            and not result["unresolved_effects"] and result["contract"] is None
            and usage["edits"] == sandbox["private_edits"] == sandbox["changed_files"] == 1
            and sandbox["prior"] is None and sandbox["verified"] is False and sandbox["patch_bytes"] > 0
            and usage["local_requests"] == usage["decisions"] == 3
            and all(usage[k] == 0 for k in ("checks", "guest_attempts", "chatgpt_requests",
                                           "api_key_calls", "codex_invocations", "invalid_actions")),
            "Unexpected private outcome or external request")
    return dict(status=result["status"], host_changes=result["host_changes"], checks=usage["checks"],
                private_edits=sandbox["private_edits"], citations=[])


def exercise(binary, home, columns):
    project = home / "checkout"
    billing = home / "billing"
    billing.mkdir()
    (billing / "fees.py").write_bytes(SIBLING_SOURCE.encode())
    (project / "shop").mkdir(parents=True)
    for relative, body in SOURCE.items():
        (project / relative).write_bytes(body.encode())
    env = dict(HOME=str(home), TMPDIR=str(home), TERM="xterm-256color", PATH="", LANG="C.UTF-8")
    # At phone width NymCode omits its version from the header.
    version = subprocess.run([binary, "--version"], env=env, cwd=project, capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=5)
    require(version.returncode == 0 and not version.stderr and version.stdout == f"nymcode {VERSION}\n".encode(),
            "Requires the matching alpha.16 binary")
    with launch(binary, home, columns, env) as (_, fd):
        welcome = step(fd)
    key = secrets.token_hex(32)
    env.update(NYMCODE_LOCAL_SECRET=key)
    state = home / "state"
    settings = SimpleNamespace(python=Path(sys.executable), fixture=True, threads=1,
                               batch_tokens=512, sha256=lab.FIXTURE)
    with lab.session(settings, home, env, service=("-B", HERE, "--peer")) as (peer, profile, _):
        args = ["chat", "--state", state, "--provider", "local", "--local-profile", profile]
        with launch(binary, home, columns, env, *args) as (child, fd):
            step(fd)
            notice = step(fd, "/permissions", permission=True)
            require(b"[y] Trusted" in notice and os.fsencode(project) in notice, "Unexpected permission prompt")
            type_code(child, fd, b"y")
            require(b"Trusted." in step(fd), "Did not enter Trusted access")
            answer = step(fd, ASK)
            checkout(project, SOURCE)
            # The answer references the original file. Replay it before the edit.
            first, = state.glob("*.nymcode")
            answered = receipt(binary, home, first, False)
            patch = step(fd, FIX)
            second, = set(state.glob("*.nymcode")) - {first}
            saved = receipt(binary, home, second, True)
            checkout(project, AFTER)
            notice = step(fd, "/permissions", permission=True)
            require(b"[s] Sandboxed" in notice, "Sandboxed permission missing")
            type_code(child, fd, b"s")
            require(b"Sandboxed for this chat." in step(fd), "Did not enter Sandboxed access")
            draft = step(fd, TRY)
            require(peer.poll() is None, "Local fixture stopped")
    require(key.encode() not in welcome + answer + patch and os.fsencode(home) not in welcome + answer + patch,
            "Private fixture data appeared in a capture")
    checkout(project, AFTER)
    checkout(billing, {"fees.py": SIBLING_SOURCE})
    third, = set(state.glob("*.nymcode")) - {first, second}
    private = private_evidence(binary, home, third)
    require(key.encode() not in draft, "Private key appeared in sandbox capture")
    return (dict(welcome=welcome, answer=answer, draft=draft, patch=patch),
            dict(answer=answered, draft=private, patch=saved))


# True xterm indexed colors for 75, 236 and 255. The normal, dim and
# basic ANSI palette are terminal preferences, as is the thin bar cursor.
BACKGROUND = "#0d1726"
BUBBLE = "48;5;236;38;5;255"
COLORS = {
    "0": "#eaf0fa", "1": "#eaf0fa", "2": "#9daec5",
    "38;5;75": "#5fafff", "1;38;5;75": "#5fafff", BUBBLE: "#eeeeee",
    "31": "#ff8e97", "32": "#77dda9", "1;33": "#ffcb72", "36": "#82d7ee",
}
TITLES = dict(welcome="New chat", answer="A question with source references",
              patch="A saved patch without tests", draft="A private edit in a sibling folder")
DESCRIPTIONS = dict(
    welcome="A fresh, signed-out terminal. No model request.",
    answer=f"Scripted local peer. {ASK} {ANSWER} See {PRICE} line 6 and {SHIP} line 4.",
    draft=f"Scripted local peer. {TRY} {SUMMARY} Neither project changed. No tests ran.",
    patch=f"Scripted local peer. {FIX} NymCode saved the change to a disposable project. No tests ran.",
)
CELL, ROW, MARGIN = 10, 24, 20


def runs(line, columns):
    """Decode one append-only line, including the composer's absolute tab stops."""
    result = []
    col = pos = 0
    style = "0"
    while pos < len(line):
        escape_at = line.find("\x1b", pos)
        if escape_at < 0:
            escape_at = len(line)
        if pos < escape_at:
            text = line[pos:escape_at]
            require(re.fullmatch(r"[ -~╭╮╯╰─│↵·…◈●•]+", text) and col + len(text) < columns,
                    "Unsupported character, width or wrapping")
            result.append((col, style, text))
            col += len(text)
            pos = escape_at
        if pos != len(line):
            control = tty.CSI.match(line, pos)
            require(control, "Unknown terminal escape")
            arg, op = control.groups()
            if op == "G":
                require(arg.isdigit() and col < int(arg) < columns, "Unexpected column jump")
                col = int(arg) - 1
            else:
                require(op == "m" and arg in COLORS, "Unknown terminal control or style")
                style = arg
            pos = control.end()
    require(style == "0", "Unclosed terminal style")
    return result


def plain(line):
    out = ""
    for col, _, text in line:
        out = out.ljust(col) + text
    return out.rstrip()


def expected(kind, columns):
    # An allowlist only. Never fill a missing line or a gap in a capture.
    header = "◈ NymCode / New chat" + (f" v{VERSION}" if columns >= 55 else "")
    working = f"● Working Ctrl+C to stop • Read {PRICE}"
    body = {
        "welcome": f"{header} What should we build? /login ChatGPT or Bedrock /help Guide",
        "answer": f"{ASK} {working} • Read {SHIP} ◈ NymCode {ANSWER} {PRICE}:6 {SHIP}:4",
        "draft": f"{TRY} ● Working Ctrl+C to stop • Read {SHOP}/billing/fees.py • Edited 1 file privately "
                 "folder1/fees.py · changed lines only @@ -1 +1 @@ -SHIPPING_CENTS = 550 +SHIPPING_CENTS = 600 "
                 f"◈ NymCode ! Sandboxed · unverified {SUMMARY} No project files were saved. /review · /export DIR",
        "patch": f"{FIX} {working} {PRICE} · changed lines only @@ -3,4 +3,4 @@ "
                 f"- return {OLD} + return {NEW} ◈ NymCode ! Unverified patch {CHANGE} "
                 "No test or verification contract was selected. Saved to project · /review for full diff",
    }[kind]
    footer = "gpt-6.2-sol · checkout" if kind == "welcome" else "Local · checkout · Trusted"
    if kind == "draft":
        footer = "Sandboxed · Local · checkout"
    rail = "─" * (columns - 3)
    keys = "Ctrl+J New line " if columns >= 55 else ""
    return " ".join((f"{body} ╭{rail}╮ │ Ask NymCode to build, fix, or explain… │ "
                     f"│ / Commands {keys}Enter ↵ │ ╰{rail}╯ {footer} ? shortcuts").split())


def view(kind, data, columns):
    """Crop above a freshly erased composer. Keep the entire submitted turn below it."""
    tty.safe(data)
    if kind != "welcome":
        _, marker, data = data.partition(b"\x1b[J" + tty.END)
        require(marker, "Missing submission boundary")
    body, marker, editor = data.rpartition(tty.PASTE)
    require(marker and body.startswith(b"\r\n") and body.endswith(b"\r\n"), "Missing composer")
    composer = tty.startup(marker + editor, "candidate", f"{columns}x{HEIGHT}")
    require(composer, "Incomplete editor")
    cells, caret, col, _ = composer
    # The final editor returns from the status line to the empty prompt.
    cursor = b"\x1b[3A" + tty.NEW
    require(editor.endswith(cursor), "Missing final caret")
    intro = body[2:-2].replace(tty.PASTE, b"").replace(tty.END, b"").split(b"\r\n")
    frame = editor[:-len(cursor)].split(b"\r\r\n")
    lines = [runs(line.decode("utf-8"), columns) for line in intro + frame]
    require(len(lines) <= HEIGHT and tuple(map(plain, lines[len(intro):])) == cells[:len(frame)],
            "Capture differs from the PTY compositor")
    require(" ".join(" ".join(map(plain, lines)).split()) == expected(kind, columns),
            "Unexpected visible content. Capture withheld.")
    return lines, (len(intro) + caret, col)


def glyphs(x, y, color, style, text):
    # As in a terminal, box drawing characters fill their cells even when
    # the local font has leading or lacks the rounded corners.
    if text.startswith("│"):
        edge = f'<path stroke="{color}" d="M{x + 5} {y}v{ROW}"/>'
        return edge + glyphs(x + CELL, y, color, style, text[1:])
    if text.startswith(("╭", "╰")):
        top = text[0] == "╭"
        require(text[-1] == ("╮" if top else "╯") and set(text[1:-1]) == {"─"}, "Invalid rail")
        mid = y + ROW // 2
        edge = y + ROW if top else y
        return (f'<path stroke="{color}" fill="none" d="M{x + 5} {edge}Q{x + 5} {mid} {x + 17} {mid}'
                f'H{x + len(text) * CELL - 17}Q{x + len(text) * CELL - 5} {mid} '
                f'{x + len(text) * CELL - 5} {edge}"/>')
    weight = ' font-weight="bold"' if style.split(";")[0] == "1" else ""
    # Browsers can collapse leading and repeated spaces in SVG <img>.
    # Place runs on the cell grid without relying on preserved whitespace.
    chunks = []
    for run in re.finditer(r"[^ ]+(?: [^ ]+)*", text):
        xs = " ".join(str(x + i * CELL) for i in range(*run.span()))
        chunks.append(f'<text x="{xs}" y="{y + 18}" fill="{color}"{weight}>{escape(run[0])}</text>')
    return "".join(chunks)


def svg(kind, lines, cursor, columns):
    pad = MARGIN if columns >= 72 else 12
    width = pad * 2 + CELL * (columns - 1)
    height = pad * 2 + ROW * len(lines)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">NymCode {VERSION} · {TITLES[kind]}</title>',
        f'<desc id="desc">{escape(DESCRIPTIONS[kind].replace(chr(10), " "))}</desc>',
        f'<rect width="{width}" height="{height}" fill="{BACKGROUND}"/>',
        '<g font-family="SFMono-Regular, Menlo, Consolas, DejaVu Sans Mono, Liberation Mono, monospace" '
        'font-size="16.6" stroke-width="1.25">',
    ]
    for i, line in enumerate(lines):
        y = pad + i * ROW
        for col, style, text in line:
            x = pad + col * CELL
            if style == BUBBLE:
                out.append(f'<rect x="{x}" y="{y}" width="{len(text) * CELL}" height="{ROW}" '
                           'fill="#303030" shape-rendering="crispEdges"/>')
            if text.strip():
                out.append(glyphs(x, y, COLORS[style], style, text))
    row, col = cursor
    out += [f'<rect x="{pad + col * CELL - 1}" y="{pad + ROW * row + 3}" '
            f'width="1.5" height="19" fill="{COLORS["38;5;75"]}"/>', '</g>', '</svg>']
    return ("\n".join(out) + "\n").encode(), (width, height)


def capture(binary, columns):
    require("NYMCODE_MANAGED_POLICY" not in os.environ, "Run in an unmanaged, disposable test environment")
    require(columns == 52 or 72 <= columns <= 86, "Choose 52 phone columns or 72 through 86 desktop columns")
    identity = lab.sha(binary)
    require(shutil.rmtree.avoids_symlink_attacks and SHOP.parent.resolve() == SHOP.parent,
            "Use a Linux host with a local /tmp")
    SHOP.mkdir(mode=0o700)
    before = SHOP.stat(follow_symlinks=False)
    try:
        screens, evidence = exercise(binary, SHOP, columns)
    finally:
        require(os.path.samestat(before, SHOP.stat(follow_symlinks=False)), "Fixture directory changed")
        shutil.rmtree(SHOP)
    require(identity == lab.sha(binary), "Executable changed during capture")
    files = {}
    images = {}
    for name, data in screens.items():
        lines, cursor = view(name, data, columns)
        body, (width, height) = svg(name, lines, cursor, columns)
        files[name + ".svg"] = body
        images[name] = dict(sha256=sha256(body).hexdigest(), width=width, height=height,
                            rows=len(lines), cursor=cursor, **evidence.get(name, {}))
    report = dict(schema="bolt.chat-capture/1", version=VERSION, binary_sha256=identity,
                  driver_sha256=lab.sha(HERE), columns=columns, terminal_rows=HEIGHT,
                  project="disposable checkout", provider="scripted local peer", inference=False,
                  images=images)
    files["capture.json"] = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    return files


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path, help="Trusted Linux alpha.16 nymcode executable")
    p.add_argument("--out", required=True, type=Path, help="New directory for the four SVGs and receipt")
    p.add_argument("--columns", type=int, default=80, help="72–86 columns or 52 for phones")
    args = p.parse_args()
    if os.path.lexists(args.out):
        p.error("Choose a fresh output directory")
    files = capture(args.binary.resolve(strict=True), args.columns)
    args.out.mkdir()
    for name, data in files.items():
        with (args.out / name).open("xb") as out:
            out.write(data)
    print("Captured welcome.svg, answer.svg, draft.svg and patch.svg. Scripted local peer. No model or project tests ran.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--peer"] and sys.argv[-1:] == ["--fixture"]:
        worker()
    else:
        main()

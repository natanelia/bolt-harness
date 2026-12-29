#!/usr/bin/env python3
"""Capture the alpha.16 permission picker, folder completion and unsent prompt from a Linux PTY."""
import argparse
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import render_chat as chat
from render_chat import CELL, COLORS, ROW, glyphs, require, tty

HOME = Path("/tmp/nymcode-tour")
DRAFT = "Why is shipping free? @../billing/"
NAMES = ("fees.py", "rates.py", "returns.py", "shipping.py", "tax.py")
TITLES = {"permissions": "Choose what NymCode can access", "picker": "Pick a file in a neighboring project",
          "filled": "Review the selected reference before sending"}


def frame(data, width):
    """Recover the exact cells with SGR colors. Cross-check text and caret with the benchmark emulator."""
    cells, y, x, visible = tty.image(data, f"{width}x{chat.HEIGHT}")
    require(visible and data.startswith(tty.PASTE), "Missing live composer")
    text = data[len(tty.PASTE):].decode()
    styles = [[None] * width for _ in cells]
    i = row = col = 0
    style = "0"
    while i < len(text):
        token = tty.CSI.match(text, i)
        if token:
            arg, op = token.groups()
            i = token.end()
            if op == "m":
                require(arg in COLORS, "Unexpected color")
                style = arg
            elif op in "KJ":
                for j in range(0 if arg == "2" else col, width):
                    styles[row][j] = None
                if op == "J":
                    for line in styles[row + 1:]:
                        line[:] = [None] * width
            elif op in "ABCDG":
                n = int(arg or 1)
                row += n * (int(op == "B") - int(op == "A"))
                col = n - 1 if op == "G" else col + n * (int(op == "C") - int(op == "D"))
            continue
        char = text[i]
        i += 1
        if char == "\r":
            col = 0
        elif char == "\n":
            row += 1
        elif char == "\b":
            col -= 1
        else:
            styles[row][col] = (char, style)
            col += 1
    require((y, x) == (row, col), "Caret position changed")
    lines = []
    for content, colors in zip(cells, styles, strict=True):
        require(content == "".join(item[0] if item else " " for item in colors).rstrip(),
                "Visible editor bytes differ")
        runs = []
        for j, char in enumerate(content):
            color = colors[j][1] if colors[j] else "0"
            if runs and runs[-1][1] == color:
                runs[-1][2] += char
            else:
                runs.append([j, color, char])
        lines.append(runs)
    return lines[:max(i + 1 for i, line in enumerate(lines) if line)], (y, x)


def svg(kind, width, lines, caret=None):
    title = TITLES[kind]
    plain = "\n".join(chat.plain(line) for line in lines)
    pad = 20 if width >= 72 else 12
    w, h = 2 * pad + (width - 1) * CELL, 2 * pad + len(lines) * ROW
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
           f'viewBox="0 0 {w} {h}" role="img" aria-labelledby="title desc">',
           f'<title id="title">NymCode {chat.VERSION} · {title}</title>',
           f'<desc id="desc">{escape(plain)}</desc>',
           f'<rect width="{w}" height="{h}" fill="{chat.BACKGROUND}"/>',
           '<g font-family="DejaVu Sans Mono, Menlo, Consolas, monospace" font-size="16.6" stroke-width="1.25">']
    for y, line in enumerate(lines):
        for x, style, body in line:
            if body.strip():
                out.append(glyphs(pad + x * CELL, pad + y * ROW, COLORS[style], style, body))
    if caret is not None:
        row, col = caret
        out.append(f'<rect x="{pad + col * CELL - 1}" y="{pad + row * ROW + 3}" '
                   f'width="1.5" height="19" fill="{COLORS["38;5;75"]}"/>')
    return ("\n".join([*out, "</g>", "</svg>"]) + "\n").encode()


def key(fd, data, marker):
    require(os.write(fd, data) == len(data), "Short input")
    return tty.receive(fd, tty.now(), lambda buf: marker in buf and re.search(rb"\r\x1b\[\d+C$", buf),
                       "file selection")[0]


def screens(binary, width):
    (HOME / "checkout").mkdir()
    (HOME / "billing").mkdir()
    for name in NAMES:
        (HOME / "billing" / name).write_bytes(b"fee = 550\n")
    env = dict(HOME=str(HOME), TMPDIR=str(HOME), TERM="xterm-256color", PATH="", LANG="C.UTF-8",
               NYMCODE_LOCAL_SECRET=secrets.token_hex(32))
    settings = SimpleNamespace(python=Path(sys.executable), fixture=True, threads=1,
                               batch_tokens=512, sha256=chat.lab.FIXTURE)
    state = HOME / "state"
    with chat.lab.session(settings, HOME, env, service=("-B", chat.HERE, "--peer")) as (_, profile, _), \
            chat.launch(binary, HOME, width, env, "chat", "--state", state,
                        "--provider", "local", "--local-profile", profile) as (child, fd):
        chat.step(fd)
        raw = chat.step(fd, "/permissions", permission=True)
        menu = raw.rsplit(tty.END, 1)[1].replace(tty.PASTE, b"").decode().strip("\r\n")
        require(all(item in menu for item in ("Offline demo", "[r] Read only", "[y] Trusted",
                    "[s] Sandboxed", "[f] Full access", "[n] Cancel", str(HOME / "checkout"))),
                "Unexpected permissions")
        choices = [chat.runs(line, width) for line in menu.split("\r\n")]
        chat.type_code(child, fd, b"s")
        ready = chat.step(fd)
        require(b"Sandboxed for this chat" in ready, "No Sandboxed grant")
        notice, editor = ready.rsplit(tty.PASTE, 1)
        tip = notice.rsplit(tty.END, 1)[1].strip(b"\r\n")
        # The unstyled confirmation uses the PTY's normal right-margin wrap.
        require(re.fullmatch(rb"[ -~]+", tip),
                "Unexpected control or variable-width text in confirmation")
        lines = [chat.runs(tip[i:i + width].decode(), width + 1) for i in range(0, len(tip), width)]
        data = tty.PASTE + editor + key(fd, DRAFT.encode() + b"\t", b"Tab fill")
        picker, caret = frame(data, width)
        visible = "\n".join(chat.plain(row) for row in picker)
        require(all(name in visible for name in NAMES) and DRAFT in visible and "Esc close" in visible,
                "Incomplete picker")
        data += key(fd, b"\t", b"fees.py")
        filled, pos = frame(data, width)
        ready_text = "\n".join(chat.plain(row) for row in filled)
        require(DRAFT + NAMES[0] in ready_text and "Sandboxed" in ready_text and "Esc close" not in ready_text,
                "Selection did not remain editable")
        key(fd, b"\x15", b"Ask NymCode")
    require(not list(state.rglob("*.nymcode")), "Unexpected task submission")
    result = dict(permissions=svg("permissions", width, choices),
                  picker=svg("picker", width, lines + picker, (len(lines) + caret[0], caret[1])),
                  filled=svg("filled", width, filled, pos))
    require(all(env["NYMCODE_LOCAL_SECRET"].encode() not in data for data in result.values()),
            "Private value appeared in capture")
    return result


def capture(binary, width, identity):
    require(chat.lab.sha(binary) == identity and width in (52, 80), "Wrong build or columns")
    require(shutil.rmtree.avoids_symlink_attacks and HOME.parent.resolve() == HOME.parent,
            "Use a Linux host with a local /tmp")
    HOME.mkdir(mode=0o700)
    original = HOME.lstat()
    try:
        files = screens(binary, width)
    finally:
        require(os.path.samestat(original, HOME.lstat()), "Changed capture directory")
        shutil.rmtree(HOME)
    require(chat.lab.sha(binary) == identity, "Changed build")
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--columns", type=int, default=80, choices=(52, 80))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    # Pin both views to the same executable as the scripted chat session.
    report = json.loads((HERE.parents[1] / "website/assets/terminal/desktop/capture.json").read_bytes())
    identity = report["binary_sha256"]
    require(report["version"] == chat.VERSION, "Regenerate chat captures first")
    files = capture(binary, args.columns, identity)
    args.out.mkdir()
    receipt = dict(schema="bolt.access-capture/1", binary=identity, version=chat.VERSION,
                   columns=args.columns, rows=chat.HEIGHT, commands=["/permissions"], inference=False,
                   drivers={path.name: chat.lab.sha(path) for path in (HERE, chat.HERE, tty.HERE)},
                   screens={name: sha256(data).hexdigest() for name, data in files.items()})
    for name, data in files.items():
        (args.out / (name + ".svg")).write_bytes(data)
    (args.out / "capture.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")

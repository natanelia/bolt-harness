#!/usr/bin/env python3
"""Offline Unix PTY test of Bolt's status line. Only send keys and local UI commands."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import sys
import tempfile
import termios
import time

START = b"\x1b[?2004h"
AT_INPUT = re.compile(rb"\x1b\[\d+A\r\x1b\[\d+C$")
CSI = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]")
UP, DOWN, LEFT, RIGHT = b"\x1b[A", b"\x1b[B", b"\x1b[D", b"\x1b[C"
MODEL = "gpt-6.2-sol"
DEFAULT = f"{MODEL} · project ? shortcuts"
FIELDS = "model,project,shortcuts"
BRANCH = "feature/fixture-branch"


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def lines(raw):
    # Compare only complete, visible row text, ignoring styles and padding.
    text = CSI.sub(b"", raw).decode("utf-8")
    return [" ".join(row.split()) for row in text.splitlines() if row.strip()]


class Chat:
    def __init__(self, fd, child, monochrome):
        self.monochrome = monochrome
        self.fd = fd
        self.child = child

    def step(self, keys, until=b""):
        if keys:
            require(os.write(self.fd, keys) == len(keys), "Incomplete PTY write")
        data = bytearray()
        deadline = time.monotonic() + 5
        while True:
            remaining = deadline - time.monotonic()
            require(remaining > 0 and self.child.poll() is None,
                    f"Missing {until!r} after {keys!r}, last bytes {data[-140:]!r}")
            # Wait for a fresh editor boundary after a command. Short deltas
            # inside the picker can be delivered across multiple reads.
            ready = data and until in data
            if ready and until == START and AT_INPUT.search(data):
                break
            if not select.select([self.fd], [], [], min(remaining, .025 if ready else .25))[0]:
                if ready and until != START:
                    break
                continue
            piece = os.read(self.fd, 8192)
            require(piece and len(data) + len(piece) < 128 * 1024, "Invalid PTY frame length")
            data.extend(piece)
            require(b"\x1b[?1049h" not in data and b"\x1b[3J" not in data, "Scrollback lost")
        if self.monochrome:
            require(not re.search(rb"\x1b\[[0-9;]+m", data), "NO_COLOR was ignored")
        return bytes(data)

    def prompt(self, keys, footer, message=None):
        if isinstance(keys, str):
            keys = (keys + "\r").encode()
        response, _, frame = self.step(keys, START).rpartition(START)
        if keys in (b"\x1b", b"\r", b"\x03") or b"\x1b[?25l" in response:
            require(response.rfind(b"\x1b[?25h") > response.rfind(b"\x1b[?25l"),
                    "Picker failed to restore cursor")
        body, rows = lines(response), lines(frame)
        require(rows, "Empty composer")
        if message:
            require(any(message in row for row in body), f"Missing {message!r} in {body[-6:]}")
        if footer is not None:
            require(rows[-1] == footer, f"Expected footer {footer!r}, received {rows[-1]!r}")
        return rows

    def picker(self):
        data = self.step(b"/statusline\r", b"Status line")
        require(b"Space" in data and b"Enter" in data, "Missing picker controls")


@contextmanager
def launch(binary, home, *args, cols=98, height=26, monochrome=False):
    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (height, cols))
        initial = termios.tcgetattr(slave)
        env = dict(HOME=str(home), PATH="", TERM="xterm-256color", LANG="C.UTF-8")
        if monochrome:
            env["NO_COLOR"] = "1"
        with subprocess.Popen([binary, *args], cwd=home / "project", env=env,
                              stdin=slave, stdout=slave, stderr=slave) as child:
            try:
                yield Chat(master, child, monochrome)
                require(os.write(master, b"\x04") == 1, "Failed to close chat")
                require(child.wait(timeout=5) == 0, "Unexpected chat exit")
                require(termios.tcgetattr(slave) == initial, "Terminal settings leaked")
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)


def exercise(binary, home):
    directory = "Library/Application Support" if sys.platform == "darwin" else ".local/state"
    config = home / directory / "bolt-harness/statusline.v1"
    project = home / "project"
    head = project / ".git/HEAD"
    head.parent.mkdir(parents=True)
    original = f"ref: refs/heads/{BRANCH}\n".encode()
    head.write_bytes(original)
    groups = []

    def saved(fields):
        require(config.is_file() and not config.is_symlink(), "Missing private preference file")
        stat = config.stat()
        require(not stat.st_mode & 0o077, "Preference is not owner-only")
        require(config.read_bytes() == fields.encode(), "Wrong order, value or extra persisted data")
        return stat.st_ino, stat.st_mtime_ns

    with launch(binary, home) as chat:
        chat.prompt(b"", DEFAULT)
        chat.prompt("/status", DEFAULT, "0 requests")
        chat.prompt("/statusline show", DEFAULT, FIELDS)
        require(not config.exists(), "Read-only commands created a preference file")
        chat.prompt("/statusline model project shortcuts", DEFAULT)
        stamp = saved(FIELDS)
        for bad in ("model not-a-field", "project project", "model model-name", "off provider"):
            chat.prompt("/statusline " + bad, DEFAULT, "Unknown or repeated")
        require(saved(FIELDS) == stamp, "Invalid input rewrote preferences")
        groups.append("read-only and invalid commands")

        chat.picker()
        for preset in (b"Minimal", b"Coding", b"Usage", b"Off"):
            chat.step(b"\t", preset)
        chat.prompt(b"\x1b", DEFAULT)
        chat.picker()
        # A pasted toggle and Enter must not save. Only the following
        # deliberate navigation key may change the picker.
        pasted = chat.step(b"\x1b[200~ \r\x1b[201~" + DOWN)
        require(b"Project" in pasted and START not in pasted, "Paste dismissed the picker")
        chat.prompt(b"\x03", DEFAULT)
        require(saved(FIELDS) == stamp, "Cancel saved a preset")
        chat.picker()
        require("› 2 Project" in " ".join(lines(chat.step(DOWN))), "Down did not focus Project")
        require("› 1 Model" in " ".join(lines(chat.step(UP))), "Up did not focus Model")
        chat.step(RIGHT)
        chat.step(LEFT)
        chat.step(RIGHT)
        swapped = f"project · {MODEL} ? shortcuts"
        chat.prompt(b"\r", swapped)
        stamp = saved("project,model,shortcuts")
        groups.append("picker navigation, reorder and cancel")

    with launch(binary, home, "chat", "--bare") as chat:
        chat.prompt(b"", DEFAULT)
        chat.prompt("/statusline provider status", "ChatGPT · Ready", "this chat only")
        chat.prompt("/statusline show", "ChatGPT · Ready", "provider,status")
        chat.prompt("/statusline branch", "git —")
        require(saved("project,model,shortcuts") == stamp, "Bare mode changed stored preferences")
        groups.append("bare isolation")

    with launch(binary, home, monochrome=True) as chat:
        chat.prompt(b"", swapped)
        chat.picker()
        require(b"Default" in chat.step(b"\t"), "Custom did not cycle to Default")
        require(b"Minimal" in chat.step(b"\t"), "Missing Minimal preset")
        chat.prompt(b"\r", MODEL)
        saved("model")
        chat.prompt("/statusline reset", DEFAULT)
        saved(FIELDS)
        groups.append("restart, no color, preset and reset")

        chat.picker()
        filtered = chat.step(b"branch")
        require(b"branch" in filtered.lower() and BRANCH.encode() not in filtered,
                "Filter was lost or branch label displayed before selection")
        chosen = chat.step(b" ")
        require(BRANCH.encode() not in chosen, "Branch label displayed before saving")
        prefix = f"{MODEL} · project · ? shortcuts · git "
        chat.prompt(b"\r", prefix + BRANCH)
        saved(FIELDS + ",branch")
        require(head.read_bytes() == original, "Branch selection changed HEAD")
        # Model a local checkout switching branches between two prompts.
        new_head = head.with_suffix(".lock")
        new_head.write_bytes(b"ref: refs/heads/changed\n")
        new_head.replace(head)
        chat.prompt("/statusline show", prefix + "changed")
        head.write_bytes(original)
        chat.prompt("/statusline show", prefix + BRANCH)
        groups.append("explicit Git selection and fresh branch label")

    with launch(binary, home) as chat:
        chat.prompt(b"", prefix + "—")
        chat.prompt("/statusline branch", "git —")
        chat.prompt("/statusline tokens input output five-hour weekly cost",
                    "tokens — · in — · out — · 5h — · weekly — · Billed cost —")
        chat.prompt("/statusline window context-used", "Window size — · Context used —")
        stamp = saved("window,context-used")
        chat.prompt("/statusline window 128000", "128.0k target · Context used —")
        chat.prompt("/statusline window 0", "128.0k target · Context used —", "/statusline window N")
        require(saved("window,context-used") == stamp, "Session window target was persisted")
        groups.append("unknown usage and session-only context")

    with launch(binary, home) as chat:
        chat.prompt(b"", "Window size — · Context used —")
        rows = chat.prompt("/statusline off", None)
        require(not any("target" in row or "Context used" in row or "? shortcuts" in row for row in rows),
                "Previous footer still visible")
        saved("off")

    with launch(binary, home, cols=42) as chat:
        hidden = chat.prompt(b"", None)
        require(hidden == chat.prompt("/statusline show", None, "Status line off"),
                "Hidden status line did not persist")
        require(DEFAULT not in hidden and not any("? shortcuts" in line for line in hidden),
                "Hidden status line displayed after restart")
        chat.picker()
        chat.step(b"\t", b"Default")
        require(chat.prompt(b"\x1b", None) == hidden, "Narrow picker failed to cancel")
        chat.prompt("/statusline reset", DEFAULT)
        saved(FIELDS)
        groups.append("hidden footer and narrow window")

    stamp = saved(FIELDS)
    for cols, height in ((23, 10), (42, 6)):
        with launch(binary, home, cols=cols, height=height) as chat:
            initial = chat.prompt(b"", None)
            after = chat.prompt("/statusline", None, "/statusline list")
            require(after == initial, "Undersized picker changed the composer")
            chat.prompt("/statusline show", initial[-1], FIELDS)
    with launch(binary, home, cols=24, height=7) as chat:
        initial = chat.prompt(b"", None)
        chat.picker()
        require(chat.prompt(b"\x1b", None) == initial, "Minimum-size picker failed to cancel")
    require(saved(FIELDS) == stamp, "Tiny terminal rewrote status preferences")
    groups.append("minimum picker size and tiny terminal fallback")

    # An unsupported preference must never yield a partially restored order or
    # be automatically overwritten on load.
    config.write_bytes(b"branch,unknown-field")
    with launch(binary, home) as chat:
        chat.prompt(b"", DEFAULT)
        chat.prompt("/statusline show", DEFAULT, FIELDS)
        saved("branch,unknown-field")
        chat.prompt("/statusline reset", DEFAULT)
        saved(FIELDS)
        groups.append("invalid preference recovery")

    require(head.read_bytes() == original and set(project.rglob("*")) == {head, head.parent},
            "Checkout changed")
    require(set(p for p in home.rglob("*") if not p.is_dir()) == {head, config},
            "Unexpected task, temporary file or other state")
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Trusted Bolt executable")
    binary = parser.parse_args().binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bolt-status-") as folder:
        passed = exercise(binary, Path(folder).resolve())
    print(json.dumps({"passed": passed, "fixture": "offline PTY"}))


if __name__ == "__main__":
    main()

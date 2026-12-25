#!/usr/bin/env python3
"""Compare real PTY input, emitted bytes and visible state on a long, warm draft."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import platform
import random
import re
import select
import tempfile
import time

from check_chat import terminal, receive
from compare import distribution, environment, require, sha
from search_fixtures import record


SEED = 381527
PREFIX = "ask › "
INDENT = "    │ "
LINES = [f"line {i:02} " + "preserve local changes " * 2 for i in range(60)] + ["tail "]
DRAFT = "\n".join(LINES).encode()
CARET = len(PREFIX) + len(LINES[-1])
# Each key has its own visible effect, and the last leaves the original draft intact.
STEPS = [("append", b"@", True, CARET + 1), ("left", b"\x02", True, CARET),
         ("right", b"\x06", True, CARET + 1), ("erase", b"\x7f", False, CARET)]


class Screen:
    """Small oracle for this ASCII draft and the two fixed single-cell prefix glyphs."""
    def __init__(self):
        self.rows = [list(PREFIX)] + [[] for _ in range(5)]
        self.row, self.col = 0, len(PREFIX)

    def render(self, encoded):
        text = encoded.decode()
        while text:
            if text.startswith("\x1b"):
                hit = re.match(r"\x1b\[(\d*)([ABCDJK])", text)
                require(hit, "Unexpected control sequence")
                count = int(hit[1] or "1")
                op = hit[2]
                if op in "KJ":
                    require(not hit[1], "Unexpected erase mode")
                else:
                    require(count > 0, "Invalid cursor movement")
                if op == "A":
                    self.row -= count
                elif op == "B":
                    self.row += count
                elif op == "C":
                    self.col += count
                elif op == "D":
                    self.col -= count
                else:
                    del self.rows[self.row][self.col:]
                    if op == "J":
                        for line in self.rows[self.row + 1:]:
                            line.clear()
                text = text[hit.end():]
            else:
                c, text = text[0], text[1:]
                if c == "\n":
                    self.row += 1
                elif c == "\r":
                    self.col = 0
                else:
                    require(32 <= ord(c) <= 126 or c in "│›", "Invalid test glyph")
                    target = self.rows[self.row]
                    if self.col >= len(target):
                        target.extend(" " * (1 + self.col - len(target)))
                    target[self.col] = c
                    self.col += 1
            require(0 <= self.row < 6 and 0 <= self.col < 90, "Wrote outside the draft")

    def verify(self, appended, column):
        expect = [PREFIX + LINES[-6], *[INDENT + text for text in LINES[-5:]]]
        if appended:
            expect[-1] += "@"
        require(["".join(row) for row in self.rows] == expect, "Visible draft changed")
        require((self.row, self.col) == (5, column), "Incorrect cursor")


def anchor(column):
    return f"\r\x1b[{column}C".encode()


def key(fd, screen, step):
    name, data, appended, column = step
    end = anchor(column)
    out = bytearray()
    start = time.perf_counter_ns()
    os.write(fd, data)
    while True:
        require(len(out) < 8192 and select.select([fd], [], [], 3)[0], "No bounded editor response")
        block = os.read(fd, 8192)
        require(block, "Terminal detached")
        out.extend(block)
        if (out.endswith(end) or (name == "append" and out == b"@")
                or (name == "left" and out == b"\x1b[D") or (name == "right" and out == b"\x1b[C")
                or (name == "erase" and out.endswith(b"\x1b[K"))):
            break
    elapsed = time.perf_counter_ns() - start
    screen.render(out)
    screen.verify(appended, column)
    return dict(ns=elapsed, bytes=len(out))


def bench(root, binaries, cycles, log):
    (root/"project").mkdir()
    record(log, dict(schema="bolt.editor/1", driver=sha(Path(__file__)), cycles=cycles, seed=SEED,
                     warmups=1, binaries={k: sha(v) for k,v in binaries.items()},
                     draft_bytes=len(DRAFT), draft_lines=len(LINES), tty=[90,24],
                     host=platform.platform(), initial=environment()))
    randomizer = random.Random(SEED)
    samples = {name:[] for name in binaries}
    with ExitStack() as manager:
        active = {}
        for name, binary in binaries.items():
            _, fd, _ = manager.enter_context(terminal(binary, root, ["chat"]))
            greeting = receive(fd, anchor(len(PREFIX)))
            require(b"\x1b[?2004hask " in greeting and b"\x1b[?1049" not in greeting,
                    "Requires the native editor with normal scrollback")
            os.write(fd, b"\x1b[200~" + DRAFT + b"\x1b[201~")
            view = Screen()
            view.render(receive(fd, anchor(CARET)))
            view.verify(False, CARET)
            active[name] = (fd, view)
        for i in range(cycles + 1):
            for arm in randomizer.sample(list(active), len(active)):
                steps = {step[0]:key(*active[arm], step) for step in STEPS}
                record(log, dict(arm=arm, trial=i, steps=steps))
                if i:
                    samples[arm].append(steps)
        for fd,_ in active.values():
            os.write(fd, b"\x15/exit\r")
    require(not any((root/"project").iterdir()), "Project changed")
    outcome = {}
    for name, data in samples.items():
        stats = {k:distribution(d[k]["ns"] for d in data) for k in data[0]}
        count = sum(sum(s["bytes"] for s in row.values()) for row in data)
        outcome[name] = dict(total_bytes=count, latency_ns=stats)
        print(name, count, "bytes", stats)
    record(log, dict(summary=outcome, final=environment()))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bolt", type=Path)
    ap.add_argument("--control", type=Path, required=True)
    ap.add_argument("--cycles", type=int, default=100)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if not 1 <= args.cycles <= 2000:
        ap.error("Choose 1 to 2,000 paired cycles")
    exes = {k:getattr(args,k).resolve(strict=True) for k in ("control","bolt")}
    with tempfile.TemporaryDirectory(prefix="bolt-editor-") as tmp, args.out.open("x") as out:
        bench(Path(tmp), exes, args.cycles, out)

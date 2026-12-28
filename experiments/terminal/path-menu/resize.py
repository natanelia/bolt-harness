#!/usr/bin/env python3
"""Shrink the PTY across menu visibility thresholds with a fill key already queued."""
import argparse
import json
from pathlib import Path
import sys
import termios

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from time_menu import authorize, case, lines, records, require, terminal

DRAFT = b"/view @../other/ra"


def exercise(exe, root, env, _, *, earlier):
    cases = []
    with terminal(exe, root, env) as chat:
        authorize(chat, "s")
        for size in [(5, 114), (28, 21)]:
            for key in [b"\r", b"\t"]:
                response = chat.step(b"\x15" + DRAFT + b"\t", b"rate.py")
                require("› rate.py" in lines(response), "Missing visible file")
                termios.tcsetwinsize(chat.fd, size)
                resized = chat.step(key)
                submitted = case.START in resized
                termios.tcsetwinsize(chat.fd, (28, 114))
                full = chat.step(b"x", b"x")
                retained = DRAFT + b"x" in full
                require(b"RATE = 40" not in resized + full, "Read a hidden selection")
                if earlier:
                    require(submitted == (key == b"\r") and retained == (key == b"\t"),
                            f"Missing regression {size} {key} {submitted} {retained}")
                else:
                    require(not submitted and retained, "Lost draft or dispatched a hidden entry")
                cases.append(dict(rows=size[0], columns=size[1], key="enter" if key == b"\r" else "tab",
                                  submitted=submitted, draft_preserved=retained))
        require(not records(root), "A model was contacted")
    return dict(cases=cases, experiment=case.sha(HERE), model_calls=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--earlier", action="store_true")
    args = parser.parse_args()
    outcome = case.run(args.binary.resolve(strict=True), False,
                       check=lambda *a: exercise(*a, earlier=args.earlier))
    print(json.dumps(outcome, indent=2, sort_keys=True))

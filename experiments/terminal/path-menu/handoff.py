#!/usr/bin/env python3
"""Reproduce the handoff window by delaying worker exit in disposable test builds."""
import argparse
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from time_menu import authorize, case, lines, records, require, terminal

WAIT_MS = 3000
MARKER = 'let _ = reply.try_send(answer);'
PAUSE = f"std::thread::sleep(std::time::Duration::from_millis({WAIT_MS}));"


def prepare(path):
    # Only a temporary archive of the specified sources is eligible.
    path = path.resolve(strict=True)
    require(path.name == "completion.rs" and path.parent.name == "chat"
            and not path.is_relative_to(HERE.parents[3]), "Patch a separate test copy only")
    data = path.read_text()
    require(data.count(MARKER) == 1 and PAUSE not in data, "Unexpected handoff")
    path.write_text(data.replace(MARKER, MARKER + "\n                " + PAUSE))
    print(case.sha(path))


def pair(exe, root, env, _, *, original):
    with terminal(exe, root, env) as chat:
        authorize(chat, "s")
        before = time.monotonic_ns()
        first = lines(chat.step(b"Read @../Ca\t", b"Cart Library/"))
        require("› Cart Library/" in first, "Missing first lookup")
        filled = lines(chat.step(b"\t", b'@"../Cart Library/'))
        require(any('Read @"../Cart Library/' in line for line in filled), "Directory was not selected")
        expected = b"Lookup busy" if original else b"fees.mjs"
        second = lines(chat.step(b"\t", expected))
        elapsed = time.monotonic_ns() - before
        rejected = any("Lookup busy" in s for s in second)
        require(elapsed < WAIT_MS * 1_000_000 and rejected == original
                and ("› fees.mjs" in second) != original, f"Unexpected handoff {second[-4:]}")
        require(not records(root), "Model received a request")
    return dict(delay_ms=WAIT_MS, elapsed_ns=elapsed, busy=rejected, model_calls=0, experiment=case.sha(HERE))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", type=Path)
    action.add_argument("--before", type=Path)
    action.add_argument("--after", type=Path)
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare)
    else:
        result = case.run((args.before or args.after).resolve(strict=True), False,
                          check=lambda *a: pair(*a, original=bool(args.before)))
        print(json.dumps(result, indent=2, sort_keys=True))

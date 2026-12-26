#!/usr/bin/env python3
"""Synthetic equivalence checks for the opt-in source.definition pack. No accounts or project execution."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def cases():
    # body, term, non-overlapping count, returned line, shortcut calls, exit
    yield b"total = 7\n", "total", 1, 1, 1, 0
    yield "π = 1\r\n价 = 2\r\nlast".encode(), "价", 1, 2, 1, 0
    yield "π = 1\r\n价 = 2\r\nlast".encode(), "last", 1, 3, 1, 0
    yield b"first\nababa\nlast\n", "aba", 1, 2, 2, 0
    yield b"first\nleft left\n", "left", 2, None, 1, 0
    yield b"same\n" * 24, "same", 24, None, 1, 0
    yield b"same\n" * 25, "same", 25, None, 1, 0
    yield b"nothing\n", "missing", 0, None, 1, 0
    yield b" " * 1021 + b"x\r\n", "x", 1, 1, 1, 0
    yield b" " * 1022 + b"x\r\n", "x", 1, 1, 2, 0
    yield b" " * 4096 + b"x\ntail\n", "x", 1, 1, 2, 0
    # The span itself fits, then JSON output overhead pushes it above 12 KiB.
    yield b" " * 12286 + b"x\n", "x", 1, None, None, 3
    # The explicit read cannot fit one full line in a 12 KiB span.
    yield b" " * 12287 + b"x\n", "x", 1, None, None, 5
    yield b"value = 0\n", "", 0, None, None, 2
    yield b"value = 0\n", "a" * 161, 0, None, None, 2


def run(binary, original):
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use an isolated fixture host without managed policy")
    target = HERE / "source.json"
    trusted = {file: file.read_bytes() for file in (original, target)}
    with TemporaryDirectory(prefix="bolt-pack-equivalence-") as name:
        home = Path(name).resolve()
        root = home / "fixture"
        root.mkdir()
        state = home / "state"
        source = root / "fees.ts"
        # There is no permission to read this file, even if a literal appears in it.
        other = root / "unselected.ts"
        other.write_bytes(b"total left same missing x last\n")
        env = dict(HOME=str(home), PATH=os.defpath, LANG="C.UTF-8", NO_COLOR="1")
        for index, (body, query, count, line, calls, exit_code) in enumerate(cases(), 1):
            source.write_bytes(body)
            def snapshot():
                return {f: (f.read_bytes(), f.stat().st_mtime_ns, f.stat().st_mode)
                        for f in root.iterdir()}
            before = snapshot()
            values = []
            for pack in (original, target):
                args = [binary, "--bare", "--no-history", "--state", state, "--json", "code",
                        "--base", root, "--read", source.name, "--extension", pack,
                        "--call", "source.definition", "--input", json.dumps({"query": query})]
                proc = subprocess.run(args, cwd=home, input=b"", capture_output=True, env=env, timeout=5)
                key = f"Fixture {index} ({pack.name}, {'control' if pack == original else 'trial'})"
                require(not proc.stderr and proc.returncode == exit_code, key + ": unexpected process outcome")
                require(snapshot() == before and not state.exists(), key + ": changed project or history")
                event = json.loads(proc.stdout)
                require(event["schema"] == "bolt.event/1" and event["seq"] == 1
                        and event["event"] == "terminal" and event["exit"] == exit_code,
                        key + ": wrong terminal event")
                if exit_code:
                    require("result" not in event, key + ": partial result disclosed")
                    values.append(event["status"])
                    continue
                result = event["result"]
                expected_calls = (2 if line else 1) if pack == original else calls
                require(event["status"] == "answered" and result["name"] == "source.definition"
                        and result["tool"] == "extension" and result["advisory"] is True
                        and result["calls"] == expected_calls, key + ": incorrect dispatch")
                expected = dict(matches=count)
                if line:
                    contents = body.splitlines(keepends=True)
                    expected = dict(path=source.name, start=line, end=line, span="s1", base="r0",
                                    text=contents[line - 1].decode("utf-8"), more=line < len(contents),
                                    editable=False, new_file=False)
                require(result["value"] == expected, key + ": wrong answer or span")
                values.append((result["value"], result["revision"]))
            require(values[0] == values[1], f"Fixture {index}: results diverged")
        require(all(file.read_bytes() == raw for file, raw in trusted.items()), "Pack changed")
        print(f"Matched {index} fixtures across both packs.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--original", type=Path, default=Path("examples/addons/source.json"))
    args = parser.parse_args()
    run(args.binary.resolve(strict=True), args.original.resolve(strict=True))

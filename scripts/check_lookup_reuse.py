#!/usr/bin/env python3
"""Linux PTY checks on live observation scope, freshness and read volume."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from bench_more import read_chars
from check_chat import PLAIN, receive, terminal
from compare import sha, require


def check(binary, root):
    project = root / "project"
    project.mkdir()
    source = project / "prices.py"
    # More than the read-counter tolerance and small enough for the
    # sealed /ask path used to verify the explicit pin.
    data = b"price = 15\n" + b"# audit\n" * 12288
    source.write_bytes(data)
    records = []
    with terminal(binary, root, ["chat", "-p", "--state", root / "private"]) as (proc, fd, _):
        receive(fd, PLAIN)

        def step(name, cmd, expect, count=None, forbid=b"NeverExpose"):
            before = read_chars(proc)
            os.write(fd, cmd.encode() + b"\r")
            block = receive(fd, PLAIN)
            total = read_chars(proc) - before
            require(expect in block and forbid not in block, (name, repr(block[-240:])))
            if count is not None:
                require(0 <= total - count * len(data) < 65536, (name, total, count))
            records.append(dict(check=name, rchar=total, expected_full_reads=count))

        step("grant", "/read prices.py", b"prices.py")
        step("first", "/find price", b"prices.py:1", 2)
        step("other_query", "/find 15", b"prices.py:1  15", 1)
        step("exact_view", "/view prices.py:1", b"price = 15", 1)
        step("absence", "/find shipping", b"0 matches", 1)
        step("pin", "/require", b"must match")
        timestamp = source.stat().st_mtime_ns
        changed = data.replace(b"15", b"17")
        source.write_bytes(changed)
        os.utime(source, ns=(timestamp, timestamp))
        step("changed_bytes", "/find price", b"price = 17", 2, b"price = 15")
        step("repeat_changed", "/find 15", b"0 matches", 1)
        step("original_requirement", "/ask Look up the old value", b"Stale evidence", None, b"nymcode login")
        step("unpin", "/require clear", b"cleared")
        step("after_task", "/find 17", b"prices.py:1  17", 2)
        other = project / "replacement.py"
        other.write_bytes(changed)
        other.replace(source)
        step("identical_replacement", "/view prices.py:1", b"price = 17", 2)
        source.write_bytes(changed + b"# api_key=NeverExpose\n")
        step("screen_tail", "/find price", b"potential credentials", None, b"price = 17")
        step("withheld_pin", "/require", b"First use")
        source.write_bytes(changed)
        step("after_error", "/find 17", b"prices.py:1  17", 2)
        step("clear", "/clear", b"cleared")
        step("grant_tree", "/context .", b"read tree")
        step("new_scope", "/find price", b"price = 17", 2)
        step("same_tree", "/find shipping", b"0 matches", 1)
        other.write_bytes(b"shipping = 99\n")
        step("added_file", "/find shipping", b"replacement.py:1", 2)
        step("other_file", "/view prices.py:1", b"price = 17", 2)
        step("tree_after_file", "/find price", b"price = 17", 2)
        step("same_file_set_new_filter", "/glob *.py", b"*.py")
        step("after_filter", "/find price", b"price = 17", 2)
        step("listing", "/files", b"contents unchecked", 0)
        step("listing_not_input", "/find price", b"price = 17", 2)
        other.unlink()
        step("deleted_file", "/find shipping", b"0 matches", 2)
        step("forget", "/forget", b"history cleared")
        step("fresh", "/find price", b"price = 17", 2)
        os.write(fd, b"/exit\r")
    require(source.read_bytes() == changed and not (root/"private").exists(), "Unexpected write")
    return dict(binary=sha(binary), length=len(data), records=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        result = check(args.binary.resolve(strict=True), Path(temp))
    if args.out:
        with args.out.open("x") as f:
            print(json.dumps(result, indent=2), file=f)
    print(f"Passed {len(result['records'])} terminal scope and read volume checks")

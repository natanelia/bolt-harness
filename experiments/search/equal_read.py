#!/usr/bin/env python3
"""Compare complete live reads against another build and simple known answers.

Offline. All inputs are generated here. The control and trial each receive
only the same path in the same source tree. No repositories or accounts.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

PAGE = 65536
STEP = PAGE - 256
MINIMUM = 8 << 20
FILE = "sample.ts"
LITERAL = "xyπ🚲"
LINE = b"export const x = 7;".ljust(255) + b"\n"
READ = ["read", FILE, "--lines", "1-3,38,751,4096"]
SEARCH = ["search", "--read", FILE, LITERAL, "unmatched", "π", "xy"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(exe, root, args):
    p = subprocess.run([exe, "--json", *args], capture_output=True, timeout=20,
                       stdin=subprocess.DEVNULL, cwd=root, env={"PATH": os.defpath, "HOME": str(root.parent)})
    require(not p.stderr and len(p.stdout.splitlines()) == 1, "Unexpected diagnostics or event count")
    event = json.loads(p.stdout)
    require(event["exit"] == p.returncode and event["seq"] == 1 and event["event"] == "terminal"
            and event["schema"] == "bolt.event/1", "Missing final result")
    if p.returncode == 0:
        result = event["result"]
        require(event["status"] == "answered" and not result["host_changes"] and not result["model_calls"]
                and result["omitted"] == 0 and result["scope"] == FILE and result["files"] == 1
                and re.fullmatch(r"[a-f0-9]{64}", result["revision"])
                and all(result[k] >= 0 for k in ("observed_us", "recheck_us")), "Incomplete scan")
        for k in ("observed_us", "recheck_us"):
            result.pop(k)
    else:
        require("result" not in event and event.get("reason"), "Disclosed rejected bytes")
    return event


def reference(args, data, result):
    require(len(data) == result["bytes"], "Wrong file length")
    if args[:len(READ)] == READ:
        lines = data.splitlines(keepends=True)
        for piece, (first, last) in zip(result["ranges"], [(1, 3), (38, 38), (751, 751), (4096, 4096)],
                                         strict=True):
            offset = sum(map(len, lines[:first-1]))
            text = b"".join(lines[first-1:last])
            require(piece == dict(start=first, end=last, path=FILE, offset=offset,
                                  next_offset=offset+len(text), text=text.decode()), "Incorrect exact range")
    elif args[0] == "search":
        for item, query in zip(result["results"], SEARCH[3:], strict=True):
            literal = query.encode()
            matches = list(re.finditer(re.escape(literal), data))
            require(item["query"] == query and item["matches"] == len(matches)
                    and item["truncated"] == (len(matches) > 8), "Wrong count or truncation")
            for hit, match in zip(item["hits"], matches[:8], strict=True):
                pos = match.start()
                require(hit["path"] == FILE and hit["byte"] == pos and hit["excerpt"].startswith(query)
                        and hit["line"] == 1+data.count(b"\n", 0, pos), "Wrong match")
    else:
        page = result["page"]
        offset = int(args[args.index("--offset")+1])
        content = data[offset:offset+int(args[args.index("--bytes")+1])]
        require(page == dict(path=FILE, line=1+data.count(b"\n", 0, offset), offset=offset,
                             next_offset=offset+len(content), more=offset+len(content)<len(data),
                             text=content.decode()), "Wrong final page")


def exercise(control, trial, work):
    root = work/"src"
    root.mkdir(mode=0o700)
    file = root/FILE
    rows = []
    padding = LINE * (12*1024*1024//len(LINE))
    needle = LITERAL.encode()
    placements = [PAGE-6, STEP*8-3, STEP*14+256-5, STEP*28-3, STEP*42-3, STEP*56+256-5,
                  STEP*70, STEP*84-3, STEP*98+256-5, STEP*112-3, MINIMUM-14]

    def check(label, args, data, outcome="answered"):
        first, second = [run(exe, root, args) for exe in (control, trial)]
        require(first == second and first["status"] == outcome, f"Different read or status in {label}")
        if outcome == "answered":
            reference(args, data, first["result"])
        rows.append(dict(label=label, status=outcome, bytes=len(data), input_sha256=digest(data)))
        return first.get("result", {}).get("revision")

    lengths = [MINIMUM-1, MINIMUM, MINIMUM+1, STEP*140+256, STEP*140+257,
               10*1024*1024, 11*1024*1024+37]
    for n in lengths:
        data = bytearray(padding[:n])
        for offset in placements:
            data[offset:offset+len(needle)] = needle
        file.write_bytes(data)
        revision = check(f"search-{n}", SEARCH, data)
        require(check(f"lines-{n}", READ, data) == revision, "Cross-operation identity mismatch")
        require(check(f"tail-{n}", ["read", FILE, "--offset", str(n-60), "--bytes", "80",
                                   "--expected-revision", revision], data) == revision, "Wrong tail identity")
        require(file.read_bytes() == data, "Input changed")
    previous = revision
    for case, value in [("encoding", b"\x80"), ("control", b"\0"), ("bidi", "\u202e".encode()),
                        ("credential-marker", b"-----BEGIN PRIVATE KEY-----"),
                        ("long-word", b"example"*7+b"123456789")]:
        for i, pos in enumerate([STEP*14-1, STEP*70+256-1, 10*1024*1024-1]):
            data = bytearray(padding[:11*1024*1024])
            data[pos:pos+len(value)] = value
            file.write_bytes(data)
            check(f"{case}-{i}", READ, data, "blocked")
    data = padding[:11*1024*1024]
    file.write_bytes(data)
    check("prior-revision", [*SEARCH, "--expected-revision", previous], data, "stale")
    check("past-end", ["read", FILE, "--line", "99999999"], data, "partial")
    require(file.read_bytes() == data and list(root.iterdir()) == [file], "Modified source tree")
    return rows


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("control", type=Path)
    cli.add_argument("trial", type=Path)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    paths = [p.resolve(strict=True) for p in (args.control, args.trial)]
    builds = [digest(p.read_bytes()) for p in paths]
    with tempfile.TemporaryDirectory(prefix="bh-reader-") as tmp:
        rows = exercise(*paths, Path(tmp))
    require([digest(p.read_bytes()) for p in paths] == builds, "Binary changed")
    result = dict(schema="bolt.equal-read/1", driver=digest(Path(__file__).read_bytes()),
                  control=builds[0], trial=builds[1], cases=rows)
    if args.out:
        with args.out.open("x") as f:
            json.dump(result, f, indent=2)
            f.write("\n")
    print(len(rows), "equal command results and expected outcomes")


if __name__ == "__main__":
    main()

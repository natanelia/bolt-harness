#!/usr/bin/env python3
"""Count actual Linux opens by the terminal on every selected file, including a nonmatch."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, require, terminal

OPEN, CLOSE = 0x20, 0x10
EVENT = struct.Struct("=iIII")


def observe(binary, root, env, _guest, *, control):
    sibling = root / "other"
    rate = sibling / "rate.py"
    side = sibling / "note.js"
    side.write_bytes(b"let seen = 3;\n")
    hidden = sibling / ".env"
    lib = ctypes.CDLL(None, use_errno=True)
    fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    require(fd >= 0, "inotify required")
    runs = []
    try:
        watches = {lib.inotify_add_watch(fd, os.fsencode(p), OPEN | CLOSE): p.name for p in [rate, side, hidden]}
        require(len(watches) == 3 and -1 not in watches, "File watch unavailable")

        def read():
            seen = {name: [] for name in watches.values()}
            # Each command is finished before drainage. OPEN and CLOSE are
            # different events so consecutive opens cannot coalesce.
            while True:
                try:
                    buf = os.read(fd, 8192)
                except BlockingIOError:
                    return seen
                require(buf and not len(buf) % EVENT.size, "Bad watch stream")
                for watch, mask, cookie, size in EVENT.iter_unpack(buf):
                    require(watch in watches and mask in (OPEN, CLOSE) and not cookie and not size,
                            "Watch lost or overflow")
                    seen[watches[watch]].append(mask)

        def count(cmd, expected, exact, *absent):
            require(not any(read().values()), "Unexpected background read")
            output = "\n".join(lines(chat.step(b"\x15" + cmd.encode() + b"\r", START)))
            require(exact in output and not any(a in output for a in absent) and not records(root),
                    f"Incorrect result or model invocation for {cmd} {output[-420:]!r}")
            seen = read()
            target = 2 if control and expected == 1 else expected
            for name, events in seen.items():
                want = 0 if name == hidden.name else target
                require(events == [OPEN, CLOSE] * want, f"Expected {want} opens on {name} after {cmd}, saw {events}")
            runs.append(dict(command=cmd, opens={name: len(events)//2 for name, events in seen.items()}))

        cmd = "/find @../other RATE"
        with terminal(binary, root, env) as chat:
            authorize(chat, "s")
            count(cmd, 2, "RATE = 40")
            count('/find-all @../other ["seen", "never"]', 1, "note.js:1")
            count('/find @../other missing', 1, "0 matches")
            stamp = side.stat()
            side.write_bytes(b"let blue = 4;\n")
            os.utime(side, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            require(side.stat().st_size == stamp.st_size, "Not a same-size replacement")
            read()  # Ignore the fixture's writable open.
            count(cmd, 2, "RATE = 40")
            count('/find @../other blue', 1, "blue = 4;", "seen = 3")
            extra = sibling / "saved.ts"
            extra.write_text("let missing = 7;\n")
            count('/find @../other missing', 2, "saved.ts:1")
            extra.unlink()
            count('/find @../other missing', 2, "0 matches", "saved.ts:1")
            count(cmd, 1, "RATE = 40")
            count('/find @../other', 0, "Use a folder and search term")
            count(cmd, 2, "RATE = 40")
            count('/find @../third OTHER', 0, "more.py:1")
            count(cmd, 2, "RATE = 40")
            authorize(chat, "r")
            count(cmd, 0, "Choose Sandboxed", "RATE = 40")
            authorize(chat, "s")
            count(cmd, 2, "RATE = 40")
            count(cmd, 1, "RATE = 40")
            authorize(chat, "s")
            count(cmd, 2, "RATE = 40")
            count(cmd, 1, "RATE = 40")
    finally:
        os.close(fd)
    return dict(searches=runs, decisions=0, control=control, fixture=case.sha(HERE.parent/"check_sandbox.py"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--control", action="store_true")
    args = parser.parse_args()

    def verify(*params):
        return observe(*params, control=args.control)

    report = case.run(args.binary.resolve(strict=True), False, check=verify)
    report["driver"] = case.sha(HERE)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

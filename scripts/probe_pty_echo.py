#!/usr/bin/env python3
"""Check whether a Linux PTY inserts its own pending echo inside a single write.

No Bolt instance, peer or shell runs in this PTY. Reject every byte other
than the numbered frame and the exact expected terminal echo, in full.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import platform
import select
import sys
import termios
import threading
from time import monotonic

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from bench_flood_chat import BLOCK, HEADER, SETTLE_NS, TRAILER, frame, lab, require, write

ECHO = b"!\b \b/stop\r\n"
SIZES = (16384, 2048)


def render(i, size):
    prefix = HEADER + f"{i:08d}".encode() + b"\r"
    body = (b"." * 63 + b"\r") * (size // 64)
    return prefix + body[:size - len(prefix) - len(TRAILER)] + TRAILER


def position(data, expected):
    """Return the unique insertion point, including either clean boundary."""
    at = data.find(ECHO)
    require(at >= 0 and data[:at] + data[at+len(ECHO):] == expected,
            "Unrecognized or damaged terminal bytes")
    return at


def receive(master, size):
    until = monotonic() + 2
    data = bytearray()
    while len(data) < size:
        timeout = until - monotonic()
        require(timeout > 0 and select.select([master], [], [], timeout)[0], "Missing redraw")
        chunk = os.read(master, size + 1 - len(data))
        require(chunk, "Lost PTY")
        data.extend(chunk)
    require(len(data) == size, "Unexpected trailing output")
    return bytes(data)


def measure(size, count):
    master, slave = os.openpty()
    run, attempted, done, cancelled = (threading.Event() for _ in range(4))
    offsets, first = Counter(), None
    quiet = SETTLE_NS / 1e9

    def produce():
        try:
            for i in range(1, count + 1):
                if not run.wait(3) or cancelled.is_set():
                    return
                run.clear()
                data = render(i, size)
                attempted.set()
                if os.write(slave, data) != size:
                    return
                done.set()
        except OSError:
            return

    thread = threading.Thread(target=produce, daemon=True)
    try:
        flags, _, _, local, _, _, chars = termios.tcgetattr(master)
        require(flags & termios.IXON and not flags & termios.IXANY
                and local & termios.ECHO and local & termios.ICANON
                and chars[termios.VSTOP] == b"\x13" and chars[termios.VSTART] == b"\x11",
                "Canonical flow control unavailable")
        thread.start()
        for i in range(1, count + 1):
            write(master, b"\x13!")
            require(not select.select([master], [], [], quiet)[0], "Unexpected output before redraw")
            run.set()
            require(attempted.wait(1), "No redraw attempt")
            attempted.clear()
            require(not select.select([master], [], [], quiet)[0] and not done.is_set(),
                    "Redraw did not block")
            write(master, b"\x15/stop\r")
            require(select.select([slave], [], [], 2)[0] and os.read(slave, 64) == b"/stop\n",
                    "Edited line lost")
            require(not select.select([master], [], [], quiet)[0], "Early output")
            write(master, b"\x11")
            data = receive(master, size + len(ECHO))
            require(done.wait(1), "Short or stalled PTY write")
            done.clear()
            at = position(data, render(i, size))
            if 0 < at < size and first is None:
                first = dict(index=i, offset=at)
            offsets[at] += 1
        return dict(bytes=size, writes=count, before=offsets[0], after=offsets[size],
                    within={str(k): v for k, v in sorted(offsets.items()) if 0 < k < size},
                    first_within=first)
    finally:
        cancelled.set()
        run.set()
        os.close(master)
        if thread.ident is not None:
            thread.join(1)
        os.close(slave)
        require(not thread.is_alive(), "Stalled PTY writer")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=2048)
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or not 1 <= args.cycles <= 32768:
        parser.error("Use Linux and between 1 and 32768 cycles.")
    require(BLOCK == SIZES[1] and frame(1) == render(1, BLOCK), "Benchmark frame changed")
    result = dict(schema="bolt.pty-echo/1", probe=lab.sha(HERE), kernel=platform.release(),
                  machine=platform.machine(), python=platform.python_version(), quiet_ns=SETTLE_NS,
                  affinity=sorted(os.sched_getaffinity(0)), cases=[measure(s, args.cycles) for s in SIZES])
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

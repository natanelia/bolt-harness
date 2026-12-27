#!/usr/bin/env python3
"""Measure the editable Linux composer, 4 MiB reads, quiescent retention and shutdown."""
import argparse
from hashlib import sha256, file_digest
import json
import os
from pathlib import Path
import platform
import re
import select
import shutil
import stat
import sys
import tempfile
from time import monotonic_ns, time_ns

from bench_layout import consistent, snapshot
from check_chat import receive, terminal
from check_churn import COUNTERS, processes
from compare import distribution, require


# One actual, colored, 90-column composer. Unlike bench_churn's plain session
# this also checks that input works and each draw reaches its final cursor move.
SCHEMA = "bolt.terminal-residency/1"
READY = b"\x1b[3A\r\x1b[3C"
PROMPT = b"\x1b[?2004h"
WARMUPS = 5
ROWS = 65536
ROW_BYTES = 64
TAIL = 192
START = ROWS - TAIL + 1
VIEW = f"/view large.py:{START}-{ROWS}"
MAX_LOG = 2 << 20


COMMON = {"event", "memory", "key_ns"}
OPEN = COMMON | {"version", "prompt_ns", "banner_sha256"}
READ = COMMON | {"read_ns", "rchar_delta", "revision", "excerpt_sha256"}
EVENT_FIELDS = {"launch": OPEN | {"index", "close_ns"}, "session": OPEN | {"grant_ns"},
                "read": READ | {"index"}, "changed": READ,
                "closed": {"event", "close_ns", "duration_ns", "restored", "scratch_removed", "records_sha256"}}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def line(number, changed=False):
    tag = "updated" if changed else "synthetic"
    return f"# {tag} row {number:06} | ".encode().ljust(ROW_BYTES - 1, b".") + b"\n"


def fixture():
    """Exactly 4 MiB. A 12 KiB excerpt ending at EOF has a unique row at every offset."""
    return b"".join(line(n) for n in range(1, ROWS + 1))


def expected(revision, changed=False):
    require(re.fullmatch("[0-9a-f]{12}", revision), "Missing displayed revision")
    prefix = (f"Local · {revision} · 1 files · {ROWS * ROW_BYTES} bytes · 0 omitted · live, rechecked\r\n"
              f"large.py · lines {START}–{ROWS} · byte {(START - 1) * ROW_BYTES} to {ROWS * ROW_BYTES}\r\n")
    tail = b"".join(line(n, changed and n == ROWS) for n in range(START, ROWS + 1))
    return prefix.encode() + tail.replace(b"\n", b"\r\n") + b"\r\n"


def validate_excerpt(frame, changed):
    before, prompt, after = frame.partition(PROMPT)
    command, marker, rest = before.partition("Local · ".encode())
    require(marker and VIEW.encode() in command and prompt and after.endswith(READY), "Incomplete terminal read")
    revision = rest[:12].decode("ascii")
    result = marker + rest
    require(result == expected(revision, changed), "Wrong bytes, offsets, file size or freshness")
    return revision, sha256(result).hexdigest()


def write_input(fd, data):
    require(os.write(fd, data) == len(data), "Short PTY input")


def exchange(fd, data, end=READY):
    started = monotonic_ns()
    write_input(fd, data)
    reply = receive(fd, end)
    elapsed = monotonic_ns() - started
    require(reply.endswith(end), "Incomplete cursor restoration")
    return elapsed, reply


def echo(fd):
    elapsed, reply = exchange(fd, b"z", b"\r\x1b[4C")
    require(b"\x1b[0mz\x1b[K" in reply, "Typed character missing from editable prompt")
    _, cleared = exchange(fd, b"\x15", b"\r\x1b[3C")  # Ctrl+U, never submit a model task.
    require(b"Ask Bolt" in cleared, "Could not restore the empty composer")
    return elapsed


def quit_terminal(child, fd):
    # pidfd avoids the sleeps used by a timeout-based subprocess wait.
    pidfd = os.pidfd_open(child.pid)
    try:
        start = monotonic_ns()
        write_input(fd, b"/exit\r")
        require(select.select([pidfd], [], [], 5)[0] and child.wait() == 0, "Unclean exit or timeout")
        return monotonic_ns() - start
    finally:
        os.close(pidfd)


def read_turn(child, fd, changed):
    def rchar():
        counts = dict(field.split(":") for field in Path("/proc", str(child.pid), "io").read_text().splitlines())
        return int(counts["rchar"])

    before = rchar()
    elapsed, frame = exchange(fd, VIEW.encode() + b"\r")
    logical_bytes = rchar() - before
    key = echo(fd)
    revision, reply = validate_excerpt(frame, changed)
    return dict(read_ns=elapsed, key_ns=key, rchar_delta=logical_bytes, revision=revision,
                excerpt_sha256=reply, memory=snapshot(child))


def session(exe, root, cycles, body, emit):
    def welcome(child, fd, start):
        greeting = receive(fd, READY)
        latency = monotonic_ns() - start
        require(greeting.endswith(READY) and greeting.count(PROMPT) == 1 and b"Ask Bolt" in greeting,
                "Expected the complete editable TUI")
        version = re.search(rb"\bv([0-9][a-zA-Z0-9.+-]{0,63})\x1b", greeting)
        require(version, "Missing Bolt version in banner")
        return dict(version=version[1].decode(), prompt_ns=latency, memory=snapshot(child),
                    key_ns=echo(fd), banner_sha256=sha256(greeting).hexdigest())

    # Exclude one startup warm-up. A fresh PTY and process per measured launch.
    for index in range(cycles + 1):
        with terminal(exe, root, []) as (child, fd, start):
            row = welcome(child, fd, start)
            shutdown = quit_terminal(child, fd)
        # The terminal helper verifies termios after the process is reaped.
        emit(dict(event="launch", index=index, close_ns=shutdown, **row))

    path = root / "project" / "large.py"
    with terminal(exe, root, []) as (child, fd, start):
        opening = welcome(child, fd, start)
        grant_ns, grant = exchange(fd, b"/read large.py\r")
        require(b"read       large.py" in grant, "Local grant failed")
        emit(dict(event="session", grant_ns=grant_ns, **opening))
        for index in range(1 - WARMUPS, cycles + 1):
            emit(dict(event="read", index=index, **read_turn(child, fd, False)))
        # Keep the same length and inode. A stale result would still have the
        # right offsets and all but one of the 192 expected lines.
        require(path.read_bytes() == body, "Terminal changed the fixture")
        with path.open("r+b") as stream:
            stream.seek(-ROW_BYTES, os.SEEK_END)
            stream.write(line(ROWS, True))
        emit(dict(event="changed", **read_turn(child, fd, True)))
        shutdown = quit_terminal(child, fd)
    require(path.read_bytes() == body[:-ROW_BYTES] + line(ROWS, True)
            and set(path.parent.iterdir()) == {path} and set(root.iterdir()) == {path.parent, exe},
            "Unexpected source change or history")
    return shutdown


def drivers():
    return {name: digest(Path(__file__).with_name(name)) for name in
            ("bench_terminal_residency.py", "bench_residency.py", "bench_churn.py", "bench_layout.py",
             "check_chat.py", "check_churn.py", "compare.py")}


def encode(row):
    return json.dumps(row, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def capture(binary, profile, cycles, out):
    require(__debug__ and sys.platform == "linux" and hasattr(os, "pidfd_open"),
            "Use ordinary Python 3.11+ on Linux with pidfd support")
    require(1 <= cycles <= 500 and profile in ("debug", "release"), "Choose 1–500 cycles and a build profile")
    require(binary.is_file() and 0 < binary.stat().st_size < (90 << 20), "Expected a binary under 90 MiB")
    started = monotonic_ns()
    body = fixture()
    binary_hash = digest(binary)
    checksum = sha256()
    with out.open("xb") as log:
        def emit(row):
            data = encode(row)
            require(log.tell() + len(data) <= MAX_LOG, "Capture size exceeded")
            log.write(data)
            log.flush()
            checksum.update(data)

        emit(dict(schema=SCHEMA, cycles=cycles, warm_reads=WARMUPS, warm_launches=1, profile=profile,
                  binary=binary_hash, binary_bytes=binary.stat().st_size, scripts=drivers(),
                  arch=platform.machine(), kernel=platform.release(), python=platform.python_version(),
                  started_ns=time_ns(), file_bytes=len(body), source_sha256=sha256(body).hexdigest(),
                  command=VIEW, pty=[24, 90]))
        with tempfile.TemporaryDirectory(prefix="bolt-pty-") as tmp:
            root = Path(tmp)
            (root / "project").mkdir()
            (root / "project/large.py").write_bytes(body)
            # One private executable inode limits sharing with unrelated sessions.
            exe = root / "bh"
            shutil.copyfile(binary, exe)
            exe.chmod(0o700)
            require(digest(exe) == binary_hash, "Private copy mismatch")
            initial_fds = len(os.listdir("/proc/self/fd"))
            shutdown = session(exe, root, cycles, body, emit)
            require(len(os.listdir("/proc/self/fd")) == initial_fds, "Leaked driver descriptor")
            require(digest(exe) == digest(binary) == binary_hash, "Changed executable during capture")
        require(not root.exists(), "Temporary directory still present")
        closing = dict(event="closed", close_ns=shutdown, duration_ns=monotonic_ns() - started,
                       restored=cycles + 2, scratch_removed=True)
        checksum.update(encode(closing))
        emit(dict(closing, records_sha256=checksum.hexdigest()))


def unique(pairs):
    data = dict(pairs)
    require(len(pairs) == len(data), "Repeated JSON field")
    return data


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def positive(row, *fields):
    require(all(type(row.get(k)) is int and row[k] > 0 for k in fields), "Invalid time or count")


def audit(path, binary=None):
    """Recompute every summary from the complete bounded raw journal."""
    require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular capture")
    with path.open("rb") as stream:
        data = stream.read(MAX_LOG + 1)
    require(len(data) <= MAX_LOG and data.endswith(b"\n"), "Oversized or torn recording")
    lines = data.splitlines(keepends=True)
    require(3 <= len(lines) <= 1012 and all(len(line) <= 8192 for line in lines), "Unexpected capture size")
    rows = [json.loads(line, object_pairs_hook=unique) for line in lines]
    require(all(type(row) is dict for row in rows), "Expected JSON objects")
    h, final = rows[0], rows[-1]
    for row in rows[1:]:
        event = row.get("event")
        require(isinstance(event, str) and row.keys() == EVENT_FIELDS.get(event), "Incomplete or unknown event")
    checksum = sha256(b"".join(lines[:-1]))
    checksum.update(encode({k: v for k, v in final.items() if k != "records_sha256"}))
    require(final.get("event") == "closed" and final.get("scratch_removed") is True
            and final.get("records_sha256") == checksum.hexdigest(),
            "Incomplete cleanup or recording checksum mismatch")
    positive(h, "cycles", "binary_bytes", "started_ns")
    positive(final, "duration_ns", "close_ns", "restored")
    n = h["cycles"]
    require(h.get("schema") == SCHEMA and h.get("profile") in ("debug", "release") and n <= 500
            and h.get("pty") == [24, 90] and h.get("warm_reads") == WARMUPS and h.get("warm_launches") == 1
            and h.get("command") == VIEW and h.get("file_bytes") == ROWS * ROW_BYTES
            and h.get("source_sha256") == sha256(fixture()).hexdigest(), "Wrong color terminal workload")
    require(all(isinstance(h.get(k), str) and h[k] for k in ("arch", "kernel", "python")),
            "Incomplete environment")
    require(valid_hash(h.get("binary")) and h["binary_bytes"] < (90 << 20)
            and type(h.get("scripts")) is dict and h["scripts"].keys() == drivers().keys()
            and all(valid_hash(v) for v in h["scripts"].values()), "Missing executable or driver identity")
    if binary is not None:
        require(binary.stat().st_size == h["binary_bytes"] and digest(binary) == h["binary"], "Wrong executable")
    require(len(rows) == n * 2 + WARMUPS + 5 and final["restored"] == n + 2, "Missing session or round")
    launches, opening = rows[1:n + 2], rows[n + 2]
    reads, changed = rows[n + 3:-2], rows[-2]
    require(opening.get("event") == "session" and changed.get("event") == "changed",
            "Expected a single persistent session and final mutation")
    positive(opening, "grant_ns")
    require(isinstance(opening.get("version"), str) and re.fullmatch("[0-9][a-zA-Z0-9.+-]{0,63}", opening["version"])
            and valid_hash(opening.get("banner_sha256")), "Wrong version or banner")
    for row in rows[1:-1]:
        positive(row, "key_ns")
        m = row.get("memory")
        require(type(m) is dict and m.keys() == {*COUNTERS, "initial_pss", "text", "data", "other"},
                "Missing counters")
        processes([m], 1)
        positive(m, "initial_pss", "text", "data", "other")
        require(consistent(m, True), "PSS components disagree")
    for index, row in enumerate([*launches, opening]):
        positive(row, "prompt_ns")
        require(row.get("version") == opening["version"] and row.get("banner_sha256") == opening["banner_sha256"],
                "Inconsistent prompt identity")
        if row is not opening:
            positive(row, "close_ns")
            require(row.get("event") == "launch" and type(row.get("index")) is int and row["index"] == index,
                    "Incomplete startup sequence")
    for index, row in enumerate([*reads, changed], 1 - WARMUPS):
        positive(row, "read_ns", "rchar_delta")
        revision = row.get("revision")
        require(isinstance(revision, str) and row.get("excerpt_sha256") ==
                sha256(expected(revision, row is changed)).hexdigest(), "Wrong terminal excerpt")
        if row is not changed:
            require(row.get("event") == "read" and type(row.get("index")) is int and row["index"] == index
                    and revision == reads[0]["revision"], "Mismatched read sequence or revision")
    require(changed["revision"] != reads[0]["revision"], "Stale terminal result")
    total = sum(row.get(field, 0) for row in rows[1:-1]
                for field in ("prompt_ns", "read_ns", "grant_ns", "key_ns", "close_ns"))
    require(total + final["close_ns"] <= final["duration_ns"], "Timings exceed total wall time")
    return summarize(h, launches[1:], opening, reads, final)


def summarize(header, launches, opening, reads, final):
    measured = reads[WARMUPS:]
    memory = [row["memory"] for row in reads[WARMUPS - 1:]]
    warm, last = memory[0], memory[-1]
    growth = {key: last[key] - warm[key] for key in warm}
    windows = [later["Pss"] - earlier["Pss"] for earlier, later in zip(memory, memory[100:])]
    deltas = {key: max(m[key] for m in memory) - warm[key] for key in ("fds", "threads")}
    retained = (max(windows) < 2048 and not any(deltas.values())) if windows else None
    idle = [row["memory"]["Pss"] for row in launches]
    peak = max(m["Pss"] for m in memory)
    return dict(schema="bolt.terminal-residency-summary/1", profile=header["profile"],
                arch=header["arch"], kernel=header["kernel"],
                version=opening["version"], binary=header["binary"], cycles=header["cycles"],
                drivers_match=header["scripts"] == drivers(), duration_ns=final["duration_ns"],
                prompt_ns=distribution([r["prompt_ns"] for r in launches]),
                first_key_ns=distribution([r["key_ns"] for r in launches]),
                shutdown_ns=distribution([r["close_ns"] for r in launches]),
                view_ns=distribution([r["read_ns"] for r in measured]),
                after_view_key_ns=distribution([r["key_ns"] for r in measured]),
                rchar_delta=distribution([r["rchar_delta"] for r in measured]),
                idle_pss_kib=distribution(idle), max_idle_pss_kib=max(idle),
                opening=opening["memory"], warm=warm, last=last, delta=growth,
                peak_prompt_pss_kib=peak, max_prompt_growth_kib=peak - warm["Pss"],
                max_100_read_growth_kib=max(windows, default=None),
                max_extra_fds=deltas["fds"], max_extra_threads=deltas["threads"],
                max_swap_pss_kib=max(m["SwapPss"] for m in memory),
                check_idle_memory=max(idle) > 8192, check_prompt_memory=peak > 32768,
                retention_guard=retained, restored_terminals=final["restored"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="operation")
    trial = commands.add_parser("run", help="Run Linux PTYs against one trusted local binary")
    trial.add_argument("binary", type=Path)
    trial.add_argument("--profile", choices=("debug", "release"), required=True)
    trial.add_argument("--cycles", type=int, default=100)
    trial.add_argument("--out", required=True, type=Path)
    replay = commands.add_parser("audit", help="Replay only the local recording")
    replay.add_argument("out", type=Path)
    replay.add_argument("--binary", type=Path, help="Also check the executable digest without running it")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.operation == "run":
            capture(args.binary, args.profile, args.cycles, args.out)
        report = audit(args.out, args.binary)
    except (OSError, ValueError, AssertionError) as exc:
        parser.error(str(exc) or "Terminal did not exit cleanly")
    print(json.dumps(report, indent=2))
    return int(report["retention_guard"] is False)


if __name__ == "__main__":
    sys.exit(main())

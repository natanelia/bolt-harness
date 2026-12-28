#!/usr/bin/env python3
"""Cross-check Linux thread-group CPU for the exact Tab workload and pair order."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import time_menu as lab
from time_menu import ARMS, case, encode, require

SCHEMA = "bolt.path-menu-cpu/1"


def clock(pid):
    get_clock = ctypes.CDLL(None).clock_getcpuclockid
    get_clock.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    get_clock.restype = ctypes.c_int
    c = ctypes.c_int()
    require(get_clock(pid, ctypes.byref(c)) == 0, "Missing process CPU clock")
    return lambda: time.clock_gettime_ns(c.value)


def measure(path, bins, n):
    require(sys.platform == "linux" and not path.exists(), "New Linux recording required")
    rows, clocks = [], {}
    trial = lab.trial

    def observed(chat, folder, i, arm):
        if arm not in clocks:
            clocks[arm] = (chat.child.pid, clock(chat.child.pid))
        pid, now = clocks[arm]
        require(pid == chat.child.pid, "Different controller in same arm")
        start = now()
        row = trial(chat, folder, i, arm)
        stop = now()
        rows.append([i, arm, start, stop])
        return row

    log = path.with_suffix(".jsonl")
    with patch.object(lab, "trial", observed):
        lab.capture(log, bins, n)
    data = dict(schema=SCHEMA, tool=case.sha(HERE), trace=case.sha(log), cpu_ns=rows)
    with path.open("xb") as out:
        out.write(encode(dict(**data, sha256=hashlib.sha256(encode(data)).hexdigest())))


def audit(path):
    require(path.suffix == ".json" and path.stat().st_size <= 65536, "Unknown CPU report")
    log = path.with_suffix(".jsonl")
    summary = lab.audit(log)
    raw = path.read_bytes()
    data = json.loads(raw)
    require(raw == encode(data) and set(data) == {"schema", "tool", "trace", "cpu_ns", "sha256"},
            "Unexpected CPU envelope")
    digest = data.pop("sha256")
    require(digest == hashlib.sha256(encode(data)).hexdigest()
            and data["schema"] == SCHEMA and data["tool"] == case.sha(HERE)
            and data["trace"] == case.sha(log), "Mismatched timing or CPU observation")
    head, *samples, _ = map(json.loads, log.read_bytes().splitlines())
    last = dict.fromkeys(ARMS, 0)
    totals = last.copy()
    require(len(samples) == len(data["cpu_ns"]) and set(head["binaries"]) == set(ARMS),
            "Incomplete CPU sample set")
    for row, (trial, arm, start, stop) in zip(samples, data["cpu_ns"], strict=True):
        require(row["trial"] == trial and type(trial) is int and arm == row["arm"]
                and type(start) is type(stop) is int and last[arm] <= start < stop,
                "CPU order or counter mismatch")
        last[arm] = stop
        # proc stat combines two counters rounded independently in ticks.
        require(abs((stop-start) - row["ticks"] * 1e9 / head["hz"]) <= 3e9 / head["hz"],
                "CPU clock contradicts recorded process ticks")
        if trial:
            totals[arm] += stop-start
    summary["group_cpu_ms"] = {k: round(v/1e6, 3) for k, v in totals.items()}
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--capture", type=Path)
    action.add_argument("--audit", type=Path)
    parser.add_argument("--first", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    args = parser.parse_args()
    if args.capture:
        require(args.first and args.candidate and args.capture.suffix == ".json", "Two builds and .json required")
        measure(args.capture, dict(first=args.first.resolve(strict=True),
                                   candidate=args.candidate.resolve(strict=True)), args.rounds)
    print(json.dumps(audit(args.capture or args.audit), sort_keys=True))

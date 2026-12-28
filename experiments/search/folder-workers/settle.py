#!/usr/bin/env python3
"""Sample the worker count at each returned editor and after one quiet interval."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from measure import CORES, START, authorize, case, fixture, lines, plan, records, require, settled, terminal

N = 100
DWELL = 0.05


def sample(binary, root, env, _):
    suite = root / "suite"
    fixture.make(suite)
    results = []
    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        pid = chat.child.pid
        for i in range(N + 1):
            # Every trial needs both visits, including the excluded warm-up.
            chat.prompt("/status", None)
            cmd, expected = plan("workers", i, 0, suite)
            raw = chat.step((cmd + "\r").encode(), START)
            start = time.monotonic_ns()
            near = settled(pid)
            require(lines(raw.partition(START)[0]) == [cmd, *expected], "Search or fallback changed")
            # This interval is part of the test workload, never the latency result.
            time.sleep(DWELL)
            later = settled(pid)
            results.append(dict(trial=i, at_editor=near, quiet=later,
                                elapsed_ns=time.monotonic_ns() - start))
        require(not records(root), "Unexpected model request")
    fixture.verify(suite)
    return dict(script=case.sha(HERE), fixture=fixture.source(), dwell_ms=int(DWELL * 1000), rows=results)


def audit(data):
    require(data["script"] == case.sha(HERE) and data["fixture"] == fixture.source()
            and data["dwell_ms"] == int(DWELL * 1000) and data["inference"] is False, "Wrong test")
    warm, *rows = data["rows"]
    require(warm["trial"] == 0 and [r["trial"] for r in rows] == list(range(1, N+1)), "Lost trials")
    start = warm["quiet"]
    end = rows[-1]["quiet"]
    for row in rows:
        require(row["elapsed_ns"] >= int(DWELL * 1e9)
                and all(row["quiet"][v] == start[v] for v in ("threads", "descriptors")),
                f"Persistent worker or descriptor at trial {row['trial']}")
    return dict(n=N, transient=sum(r["at_editor"]["threads"] > start["threads"] for r in rows),
                threads=start["threads"], descriptors=start["descriptors"],
                first_pss_kib=start["pss_kib"], last_pss_kib=end["pss_kib"],
                peak_pss_kib=max(r["quiet"]["pss_kib"] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--binary", type=Path)
    source.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.binary:
        require(sys.flags.isolated and sys.dont_write_bytecode and sys.flags.no_site and __debug__
                and sorted(os.sched_getaffinity(0)) == CORES, "Use python3 -ISB on CPUs 0–3")
        report = case.run(args.binary.resolve(strict=True), False, check=sample)
        print(json.dumps(report, separators=(",", ":"), sort_keys=True))
        audit(report)
    else:
        print(json.dumps(audit(json.loads(args.audit.read_bytes())), sort_keys=True))

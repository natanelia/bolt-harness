#!/usr/bin/env python3
"""Measure simultaneous local task admission. No model, guest or project execution."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import platform
from pathlib import Path
import random
import re
import select
import statistics
import subprocess
import tempfile
import threading
from time import monotonic_ns

from compare import environment, require, sha, terminal

SEED = 30129
SOURCE = b"export const label = 'Grey';\n"
INPUT = (b'{"op":"inspect","path":"view.ts"}\n'
         b'{"op":"finish","answer":"It is here","refs":["s1"]}\n')
ARMS = ("control", "candidate")


def first_decision(child):
    data = bytearray()
    stop = monotonic_ns() + 10**10
    while len(data) < 128*1024:
        wait = max(0, (stop - monotonic_ns()) / 1e9)
        require(wait and select.select([child.stdout], [], [], wait)[0], "Missing admission outcome")
        chunk = os.read(child.stdout.fileno(), 8192)
        require(chunk, "Short stream")
        data.extend(chunk)
        if data.endswith(b"\n"):
            event = json.loads(data.splitlines()[-1])
            if event["event"] in ("decision_required", "terminal"):
                return data, event["event"] == "decision_required"
    raise ValueError("Admission output exceeded limit")


def client(sync, root, state, binary, limit):
    cmd = [binary, "--json", "--state", state, "--bare", "--timeout", "30",
           "--pool-mib", str(limit), "ask", "Where is the label?",
           "--provider", "session", "--read", "view.ts"]
    sync.wait(timeout=10)
    start = monotonic_ns()
    with subprocess.Popen(cmd, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as child:
        try:
            data, admitted = first_decision(child)
            ready = monotonic_ns()
            # Keep all leases live until every process is admitted or rejected.
            sync.wait(timeout=15)
            tail, err = child.communicate(INPUT if admitted else b"", timeout=15)
        except BaseException:
            sync.abort()
            child.kill()
            child.wait()
            raise
        end = monotonic_ns()
        events = terminal(data + tail)
        final = events[-1]
        require(not err and child.returncode == final["exit"], "Unexpected process status")
        result = dict(begin=start, ready=ready, end=end)
        if admitted:
            r = final["receipt"]
            require(r["exit"] == 0 and r["status"] == final["status"] == "answered"
                    and r["usage"]["decisions"] == 2 and r["usage"]["guest_attempts"] == 0
                    and not r["host_changes"] and not r["unresolved_effects"]
                    and r["limits"]["pool_mib"] == limit, "Unexpected investigation")
            a = r["memory"]["pool"]
            require(a["safety_margin_mib"] == 128 and a["reserved_mib"] == 32
                    and a["effective_limit_mib"] == limit
                    and a["committed_before_mib"] == 32*a["participants_before"],
                    "Inconsistent pool observation")
            result.update(status="answered", peers=a["participants_before"])
        else:
            require(len(events) == 1 and final["exit"] == 3 and final["status"] == "exhausted",
                    f"Unexpected refusal {final.get('reason')!r}")
            reason = final.get("reason", "")
            if reason.startswith("Another task is reserving shared memory."):
                result.update(status="busy")
            else:
                require(reason.startswith("Shared admission declined."), "Unexpected refusal")
                result.update(status="capacity")
        return result


def schedule(cycles):
    rng = random.Random(SEED)
    for trial in range(cycles+1):
        order = list(ARMS)
        rng.shuffle(order)
        for arm in order:
            yield trial, arm


def collect(args):
    paths = dict(zip(ARMS, (args.control.resolve(strict=True), args.candidate.resolve(strict=True))))
    binaries = {a: sha(p) for a, p in paths.items()}
    count = args.workers
    limit = 128 + 32*args.slots
    with tempfile.TemporaryDirectory(prefix="bolt-pool-") as temp, args.out.open("x") as data:
        def record(**item):
            print(json.dumps(item, separators=(",", ":")), file=data, flush=True)
        home = Path(temp)
        root = home / "code"
        root.mkdir()
        (root / "view.ts").write_bytes(SOURCE)
        record(schema="bolt.admission/1", seed=SEED, binaries=binaries, driver=sha(Path(__file__)),
               workers=count, slots=args.slots, limit=limit, cycles=args.cycles, start=environment(),
               host=platform.system(), architecture=platform.machine(), kernel=platform.release())
        with ThreadPoolExecutor(max_workers=count) as executor:
            for trial, arm in schedule(args.cycles):
                state = home / f"{trial}-{arm}"
                state.mkdir(mode=0o700)
                sync = threading.Barrier(count)
                work = [executor.submit(client, sync, root, state, paths[arm], limit) for _ in range(count)]
                rows = [f.result() for f in work]
                since = min(r["begin"] for r in rows)
                for row in rows:
                    for key in ("begin", "ready", "end"):
                        row[key] -= since
                record(trial=trial, arm=arm, rows=rows)
        require(binaries == {a: sha(p) for a, p in paths.items()}
                and (root / "view.ts").read_bytes() == SOURCE, "Input changed")
        record(end=environment())


def audit(path):
    with path.open() as lines:
        return check_records(iter(map(json.loads, lines)))


def check_records(records):
    h = next(records, {})
    require(h.get("schema") == "bolt.admission/1" and h["seed"] == SEED
            and 1 <= h["slots"] <= h["workers"] <= 10
            and h["limit"] == 128 + h["slots"]*32 and 1 <= h["cycles"] <= 500
            and set(h["binaries"]) == set(ARMS)
            and all(re.fullmatch("[a-f0-9]{64}", digest)
                    for digest in [h["driver"], *h["binaries"].values()]), "Bad experiment")
    times = {a: [] for a in ARMS}
    outcomes = {a: dict(answered=0, busy=0, capacity=0, full=0) for a in ARMS}
    for n, arm in schedule(h["cycles"]):
        group = next(records, {})
        rows = group.get("rows", [])
        require(group.get("trial") == n and group["arm"] == arm and len(rows) == h["workers"],
                "Batch order or number of requests changed")
        peers = [r["peers"] for r in rows if r["status"] == "answered"]
        require(all(type(p) is int for p in peers) and 1 <= len(peers) <= h["slots"]
                and sorted(peers) == list(range(len(peers))),
                "Oversubscribed pool or missing admission")
        if any(r["status"] == "capacity" for r in rows):
            require(len(peers) == h["slots"], "Unexpected capacity denial")
        for r in rows:
            require(r["status"] in ("answered", "busy", "capacity")
                    and (r["status"] == "answered") == ("peers" in r)
                    and all(type(r[k]) is int for k in ("begin", "ready", "end"))
                    and 0 <= r["begin"] < r["ready"] <= r["end"] < 60*10**9, "Bad outcome")
            if n:
                outcomes[arm][r["status"]] += 1
        require(min(r["begin"] for r in rows) == 0 and
                min(r["end"] for r in rows) >= max(r["ready"] for r in rows), "Early release")
        if n:
            outcomes[arm]["full"] += len(peers) == h["slots"]
            times[arm].append(max(r["ready"] for r in rows))
    done = object()
    require("end" in next(records, {}) and next(records, done) is done, "Unfinished or trailing data")
    for arm, intervals in times.items():
        print(h["workers"], h["slots"], arm, outcomes[arm], "median / p95 admission ms",
              round(statistics.median(intervals)/1e6, 3),
              round(sorted(intervals)[(95*len(intervals)-1)//100]/1e6, 3))
    return outcomes


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control", type=Path, nargs="?")
    p.add_argument("candidate", type=Path, nargs="?")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--slots", type=int)
    p.add_argument("--cycles", type=int, default=3)
    p.add_argument("--out", type=Path)
    p.add_argument("--audit", type=Path, nargs="+")
    args = p.parse_args()
    if args.audit:
        for path in args.audit:
            audit(path)
        return
    if args.slots is None:
        args.slots = args.workers
    if os.name != "posix":
        p.error("Concurrent pipe collection requires a POSIX host")
    if not (args.control and args.candidate and args.out and
            1 <= args.cycles <= 500 and 1 <= args.slots <= args.workers <= 10):
        p.error("Provide two binaries, --out, 1–500 cycles and 1–10 workers with 1–workers slots")
    collect(args)
    audit(args.out)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Compare a complete three-page terminal read and its individual steps on Linux."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import tempfile
from time import monotonic_ns as clock

from bench_churn import child_snapshot, PAGE
from bench_ranges import FILE, source, WIDTH
from check_chat import PLAIN, receive, terminal
from compare import distribution, environment, require, sha
from search_fixtures import record


SEED = 952137
STEPS = ("view", "more", "last")
ARMS = ("baseline", "candidate")


def read_chars(proc):
    # Includes successful reads from all descriptors, e.g. terminal input.
    rows = Path("/proc", str(proc.pid), "io").read_text().splitlines()
    return int(dict(row.split(":",1) for row in rows)["rchar"])


def observe(peer, length, prefix):
    proc, fd = peer
    replies, timings, reads = [], {}, {}
    for i, step in enumerate(STEPS):
        command = f"/view {FILE}\r".encode() if not i else b"/more\r"
        before = read_chars(proc)
        start = clock()
        require(os.write(fd, command) == len(command), "Incomplete terminal input")
        block = receive(fd, PLAIN, 15)
        timings[step] = clock() - start
        reads[step] = read_chars(proc) - before
        start_byte, end_byte = PAGE*i, PAGE*(i+1)
        header = f"{FILE} · byte {start_byte} to {end_byte}\r\n".encode()
        text = prefix[start_byte:end_byte].replace(b"\n", b"\r\n")
        require(block.count(header+text) == 1 and f"{length} bytes".encode() in block
                and b"live, rechecked" in block and b"0 omitted" in block
                and b"next page of this revision" in block, "Incomplete or wrong page")
        replies.append(hashlib.sha256(block).hexdigest())
    return dict(ns=timings, rchar=reads, output=replies, process=child_snapshot(proc))


def summarize(rows):
    result = {}
    for arm in ARMS:
        samples = [s for s in rows if s["arm"] == arm and s["trial"]]
        result[arm] = {step:distribution([s["ns"][step] for s in samples]) for step in STEPS}
        result[arm]["total"] = distribution([sum(s["ns"].values()) for s in samples])
    return result


def measure(args, root, output):
    project = root/"project"
    project.mkdir()
    path = project/FILE
    size = args.kib*1024
    with path.open("x", encoding="ascii") as stream:
        for n in range(1, size//WIDTH+1):
            stream.write(source(n))
    require(path.stat().st_size == size, "Bad file size")
    prefix = "".join(source(n) for n in range(1, PAGE*len(STEPS)//WIDTH+1)).encode()
    files = dict(baseline=args.baseline.resolve(strict=True), candidate=args.candidate.resolve(strict=True))
    identity = sha(path)
    tools = {key:sha(file) for key,file in files.items()}
    order, signature, rows = random.Random(SEED), None, []
    with ExitStack() as terms:
        peers, launch = {}, {}
        for arm, exe in files.items():
            proc, fd, start = terms.enter_context(terminal(exe, root,
                ["chat", "--state", root/arm, "--read", FILE, "-p"]))
            require(FILE.encode() in receive(fd, PLAIN), "Missing selection")
            launch[arm] = clock() - start
            peers[arm] = proc,fd
        record(output, dict(schema="bolt.next-page/1", seed=SEED, cycles=args.cycles, bytes=size, page=PAGE,
                            source=identity, script=sha(Path(__file__)), executables=tools, startup_ns=launch,
                            host=platform.platform(), initial=environment(), cpu=next(x.split(":",1)[1].strip()
                            for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name")),
                            quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for trial in range(args.cycles+1):
            for arm in order.sample(ARMS, len(ARMS)):
                # Do not let a later controller use the preceding trial's
                # live observation for the first measured /view.
                if trial:
                    _, fd = peers[arm]
                    os.write(fd, b"/forget\r")
                    require(b"history cleared" in receive(fd, PLAIN), "Live observation persisted")
                row = dict(trial=trial, arm=arm, **observe(peers[arm], size, prefix))
                signature = signature or row["output"]
                require(signature == row["output"], "Different revision, rendering or text")
                record(output, row)
                rows.append(row)
            if trial and trial % 25 == 0:
                print(f"Checked {trial}/{args.cycles} rounds", flush=True)
        for _,fd in peers.values():
            os.write(fd,b"/exit\r")
    require(identity == sha(path) and list(root.iterdir()) == [project] and list(project.iterdir()) == [path]
            and all(sha(p) == tools[k] for k,p in files.items()), "File, history or binary changed")
    record(output, dict(summary=summarize(rows), final=environment()))


def audit(path, verbose=True):
    with path.open() as log:
        h = json.loads(next(log))
        size = h["bytes"]
        require(h["schema"]=="bolt.next-page/1" and h["seed"]==SEED and h["page"]==PAGE
                and 1 <= h["cycles"] <= 500 and 64*1024 <= size <= 32768*1024 and size % 1024 == 0
                and set(h["executables"]) == set(ARMS) and set(h["startup_ns"]) == set(ARMS),
                "Unexpected benchmark parameters")
        expected = hashlib.sha256()
        for n in range(1, size//WIDTH+1):
            expected.update(source(n).encode())
        require(expected.hexdigest() == h["source"], "Wrong fixture")
        order, signature, rows = random.Random(SEED), None, []
        for trial in range(h["cycles"]+1):
            for arm in order.sample(ARMS, len(ARMS)):
                r = json.loads(next(log))
                signature = signature or r["output"]
                require((r["trial"], r["arm"]) == (trial,arm) and set(r["ns"]) == set(STEPS)
                        and set(r["rchar"]) == set(STEPS) and all(x > 0 for x in r["ns"].values())
                        and r["output"] == signature and len(set(signature)) == len(STEPS)
                        and r["process"]["Pss"] > 0 and r["process"]["fds"] > 0
                        and r["process"]["threads"] > 0, "Lost or changed step")
                for step in STEPS:
                    # The /proc counter also includes policy checks, admission
                    # data and the submitted command. Avoid attributing those
                    # bytes to project I/O. The extra reads must be bounded.
                    passes = 2 if arm == "baseline" or step == "view" else 1
                    require(0 <= r["rchar"][step] - passes*size < min(size, 65536), "Unexpected read volume")
                rows.append(r)
        totals = summarize(rows)
        end = json.loads(next(log))
        require(totals == end["summary"] and "final" in end and not log.read(), "Wrong summary")
    if verbose:
        for arm in ARMS:
            print(arm, *[f"{key} {d['p50']/1e6:.2f}/{d['p95']/1e6:.2f} ms" for key,d in totals[arm].items()])
    return totals


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("baseline", type=Path, nargs="?")
    cli.add_argument("candidate", type=Path, nargs="?")
    cli.add_argument("--audit", type=Path)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--cycles", type=int, default=5)
    cli.add_argument("--kib", type=int, default=1024)
    args = cli.parse_args()
    if args.audit:
        if args.baseline or args.candidate or args.out:
            cli.error("Use --audit alone")
        return audit(args.audit)
    if not args.baseline or not args.candidate or not args.out or not 1 <= args.cycles <= 500 or not 64 <= args.kib <= 32768:
        cli.error("Use BASELINE CANDIDATE --out FILE and 64 to 32768 KiB, 1 to 500 cycles")
    with tempfile.TemporaryDirectory(prefix="bolt-page-") as tmp, args.out.open("x") as output:
        measure(args, Path(tmp), output)
    audit(args.out)


if __name__ == "__main__":
    main()

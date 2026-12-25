#!/usr/bin/env python3
"""Compare fresh and successive local queries in two running Bolt terminals."""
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

from bench_churn import child_snapshot
from bench_more import ARMS, read_chars
from bench_ranges import FILE, WIDTH, source
from check_chat import PLAIN, receive, terminal
from compare import distribution, environment, require, sha
from search_fixtures import record


SCHEMA = "bolt.lookup-comparison/1"
SEED = 462283
NAMES = ("list", "page_two", "page_three")
QUERIES = ("first", "late", "miss", "middle")


def name(index, files):
    return f"block{index:04d}.ts" if files > 1 else FILE


def fixture(kib, files, root=None):
    total = kib*1024//WIDTH
    per_file = total//files
    digest = hashlib.sha256()
    for i in range(files):
        filename = name(i, files)
        digest.update(filename.encode())
        def chunks():
            for start in range(1+i*per_file, 1+(i+1)*per_file, 1024):
                yield "".join(source(j) for j in range(start, min(start+1024, 1+(i+1)*per_file))).encode()
        if root is not None:
            with (root/filename).open("xb") as f:
                for part in chunks():
                    digest.update(part)
                    f.write(part)
        else:
            for part in chunks():
                digest.update(part)
    return digest.hexdigest()


def commands(kib, files):
    lines = kib*1024//WIDTH
    per_file = lines//files
    if files != 1:
        for i, step in enumerate(NAMES):
            yield step, "/more" if i else "/files", [f"{files} matching files", "contents unchecked",
                                                     *["  "+name(n, files) for n in range(i*32, (i+1)*32)]]
    for step, index in zip(QUERIES, [1, lines, 0, lines//2+1], strict=True):
        if not index:
            yield step, "/find value_absent", ["0 matches", "live, rechecked"]
        elif step == "middle" and files == 1:
            yield step, f"/view {FILE}:{index}", [source(index).rstrip(), "live, rechecked"]
        else:
            filename = name((index-1)//per_file, files)
            yield step, f"/find value{index:08d}", [f"{filename}:{(index-1)%per_file+1}  ",
                                                    source(index).removeprefix("export const ").rstrip(), "1 matches", "live, rechecked"]


def observe(peer, kib, files):
    proc, fd = peer

    def submit(cmd):
        data = (cmd+"\r").encode()
        require(os.write(fd, data) == len(data), "Short terminal input")
        return receive(fd, PLAIN, 15)

    # Start each measured sequence from a fresh selection. Neither arm
    # carries a previous revision into the first query of the next trial.
    require(b"selection cleared" in submit("/clear"), "Old selection")
    require(b"read tree" in submit("/context .") if files > 1 else
            FILE.encode() in submit("/read "+FILE), "Missing selection")
    timings, reads, hashes = {}, {}, {}
    for step, command, expected in commands(kib, files):
        start = read_chars(proc)
        t = clock()
        reply = submit(command)
        timings[step] = clock()-t
        reads[step] = read_chars(proc)-start
        require(all(s.encode() in reply for s in expected), (step, command, repr(reply[-260:])))
        hashes[step] = hashlib.sha256(reply).hexdigest()
    return dict(ns=timings, rchar=reads, output=hashes, process=child_snapshot(proc))


def summary(rows, files):
    groups = dict(whole=(), queries=QUERIES, first=("first",), subsequent=QUERIES[1:])
    if files > 1:
        groups.update(listing=NAMES, later_pages=NAMES[1:])
    result = {}
    for label, steps in groups.items():
        by_arm = {}
        for arm in ARMS:
            samples = [r for r in rows if r["arm"] == arm and r["trial"]]
            by_arm[arm] = [sum(time for k, time in r["ns"].items() if not steps or k in steps)
                           for r in samples]
        pairs = list(zip(*by_arm.values(), strict=True))
        result[label] = {arm:distribution(vals) for arm, vals in by_arm.items()}
        result[label].update(faster=sum(y < x for x, y in pairs),
                             ratio=distribution([y/x for x, y in pairs]))
    return result


def measure(args, root, out):
    project = root / "project"
    project.mkdir()
    kib, files = args.kib, args.files
    identity = fixture(kib, files, project)
    paths = dict(baseline=args.baseline.resolve(strict=True), candidate=args.candidate.resolve(strict=True))
    ids = {k:sha(p) for k, p in paths.items()}
    order, signature, rows = random.Random(SEED), None, []
    initial = environment()
    with ExitStack() as terms:
        peers = {}
        for arm, exe in paths.items():
            proc, fd, _ = terms.enter_context(terminal(exe, root, ["chat", "--state", root/arm, "-p"]))
            require(b"No files selected" in receive(fd, PLAIN), "Missing greeting")
            peers[arm] = proc, fd
        record(out, dict(schema=SCHEMA, seed=SEED, cycles=args.cycles, files=files, kib=kib,
                         fixture=identity, script=sha(Path(__file__)), executables=ids,
                         host=platform.platform(), initial=initial, baseline_reuses=args.baseline_reuses,
                         cpu=next(x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                                  if x.startswith("model name")),
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for trial in range(args.cycles+1):
            for arm in order.sample(ARMS, len(ARMS)):
                row = dict(trial=trial, arm=arm, **observe(peers[arm], kib, files))
                signature = signature or row["output"]
                require(signature == row["output"], "Rendering or revision changed")
                record(out, row)
                rows.append(row)
            if trial and trial % 25 == 0:
                print(f"Checked {trial}/{args.cycles} rounds", flush=True)
        for _, fd in peers.values():
            os.write(fd, b"/exit\r")
    actual = hashlib.sha256()
    for p in sorted(project.iterdir()):
        actual.update(p.name.encode())
        with p.open("rb") as f:
            for part in iter(lambda: f.read(65536), b""):
                actual.update(part)
    require(actual.hexdigest() == identity and list(root.iterdir()) == [project]
            and all(sha(p) == ids[k] for k, p in paths.items()), "History, input or executable changed")
    record(out, dict(summary=summary(rows, files), final=environment()))


def valid(kib, files, cycles):
    return (64 <= kib <= 32768 and files in (1, 128, 1024, 8192) and
            kib*1024 % (WIDTH*files) == 0 and 1 <= cycles <= 500)


def audit(path, verbose=True):
    with path.open() as f:
        h = json.loads(next(f))
        kib, files, cycles = h["kib"], h["files"], h["cycles"]
        size = kib*1024
        require(h["schema"] == SCHEMA and h["seed"] == SEED and valid(kib, files, cycles)
                and set(h["executables"]) == set(ARMS) and h["fixture"] == fixture(kib, files),
                "Unexpected parameters")
        expected = {k for k, _, _ in commands(kib, files)}
        baseline_reuses = h.get("baseline_reuses", False)
        require(type(baseline_reuses) is bool, "Unknown baseline read strategy")
        order, signature, rows = random.Random(SEED), None, []
        for trial in range(cycles+1):
            for arm in order.sample(ARMS, len(ARMS)):
                r = json.loads(next(f))
                signature = signature or r["output"]
                require((r["trial"], r["arm"]) == (trial, arm)
                        and set(r["ns"]) == set(r["rchar"]) == set(r["output"]) == expected
                        and r["output"] == signature and len(set(signature.values())) == len(expected)
                        and all(v > 0 for v in r["ns"].values())
                        and r["process"]["Pss"] > 0 and r["process"]["threads"] > 0
                        and r["process"]["fds"] > 0, "Lost step or changed answer")
                for step in expected:
                    fresh = (arm == "baseline" and not baseline_reuses) or step == "first"
                    passes = 0 if step in NAMES else (2 if fresh else 1)
                    require(0 <= r["rchar"][step] - passes*size < min(size, 65536),
                            ("Unexpected read volume", step, r["rchar"][step], passes*size))
                rows.append(r)
        totals = summary(rows, files)
        end = json.loads(next(f))
        require(totals == end["summary"] and "final" in end and not f.read(), "Incomplete or changed summary")
    if verbose:
        print(json.dumps(totals))
    return totals


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path, nargs="?")
    p.add_argument("candidate", type=Path, nargs="?")
    p.add_argument("--files", type=int, default=1)
    p.add_argument("--kib", type=int, default=512)
    p.add_argument("--cycles", type=int, default=100)
    p.add_argument("--baseline-reuses", action="store_true",
                   help="require five full source reads in both arms, including two on the first lookup")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.audit:
        if args.baseline or args.candidate or args.baseline_reuses:
            p.error("Use --audit FILE alone")
        audit(args.audit)
        return
    if not args.baseline or not args.candidate or not valid(args.kib, args.files, args.cycles):
        p.error("Supply BASELINE CANDIDATE --out FILE, 1–500 trials, 1/128/1024/8192 files and 64–32768 KiB total")
    with tempfile.TemporaryDirectory(prefix="bh-lookups-") as root, args.out.open("x") as f:
        measure(args, Path(root), f)
    audit(args.out)


if __name__ == "__main__":
    main()

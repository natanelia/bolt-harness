#!/usr/bin/env python3
"""Pair complete offline command invocations, including CLI startup. Linux only."""
import argparse
import hashlib
import json
import os
import platform
import random
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from compare import distribution, environment, require, sha
from search_fixtures import clean_env, record

SOURCE = Path(__file__).with_name("measure_child.cpp")
SEED = 119720
PATH = "entry.py"
BODY = "# shipping\nunit_price = 53\n"
ANSWER = "The price is defined on the second line."
CASES = {
    "version": ["--version"],
    "read": ["read", PATH, "--bytes", "256"],
    "search": ["search", "--read", PATH, "unit_price", "absent"],
    "ask": ["ask", "Where is the price?", "--provider", "session", "--read", PATH,
            "--focus", PATH, "--max-decisions", "1"],
}


def help_text(paths, project, env):
    def usage(binary, args):
        reply = subprocess.run(["bh", *args, "--help"], executable=binary, cwd=project, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=8, check=True)
        require(b"Usage:" in reply.stdout and not reply.stderr, "Unexpected help response")
        return reply.stdout

    pending = [[], ["tui"], ["list"]]
    summary = {}
    for command in pending:
        original, trial = [usage(p, command) for p in paths.values()]
        require(original == trial, f"Help changed for {command}")
        summary[" ".join(command) or "bh"] = hashlib.sha256(original).hexdigest()
        if b"Commands:\n" in original:
            catalog = original.split(b"Commands:\n", 1)[1].split(b"\n\n", 1)[0]
            names = re.findall(rb"^  ([a-z][a-z0-9-]*) +", catalog, re.M)
            require(names and len(command) < 4, "Invalid command list")
            pending.extend([*command, name.decode()] for name in names if name != b"help")
    require(len(summary) >= 26 and {"chat", "tui", "login status", "list"} <= summary.keys(),
            "Incomplete command inventory")
    return summary


def measure(launcher, exe, project, env, case):
    data = b""
    prefix = [] if case == "version" else ["--json", "--no-history", "--state", "../state"]
    if case == "ask":
        data = (json.dumps(dict(op="finish", refs=["s1"], answer=ANSWER)) + "\n").encode()
    child = subprocess.run([launcher, exe, *prefix, *CASES[case]], cwd=project, env=env,
                           input=data, capture_output=True, timeout=25)
    require(child.returncode == 0, (case, child.returncode, child.stdout[-160:]))
    stats = json.loads(child.stderr)
    require(stats["maxrss_kib"] > 0 and stats["wall_ns"] > 0, "No wait4 accounting")
    if case == "version":
        require(child.stdout.startswith(b"bh ") and child.stdout.count(b"\n") == 1, "Bad version")
        return stats, child.stdout.decode().strip()
    events = list(map(json.loads, child.stdout.splitlines()))
    require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == index
                           and (e["event"] == "terminal") == (index == len(events))
                           for index, e in enumerate(events, 1)), "Broken event stream")
    require(events[-1]["status"] == "answered" and events[-1]["exit"] == 0, "Unexpected verdict")
    if case == "ask":
        receipt = events[-1]["receipt"]
        excerpts = [e["result"] for e in events if e.get("op") == "inspect"]
        require(len(excerpts) == 1 and excerpts[0]["text"] == BODY and receipt["answer"] == ANSWER
                and receipt["usage"]["decisions"] == 1 and not receipt["host_changes"]
                and len(receipt["references"]) == 1 and receipt["references"][0]["path"] == PATH,
                "Wrong investigation")
        stats["controller_us"] = receipt["elapsed_us"]
        return stats, receipt["base"]
    result = events[-1]["result"]
    require(len(events) == 1 and result["files"] == 1 and result["bytes"] == len(BODY)
            and result["view"] == "live, rechecked" and not result["host_changes"], "Wrong scan")
    if case == "search":
        hit, miss = result["results"]
        require(hit["query"] == "unit_price" and hit["matches"] == 1
                and hit["hits"] == [dict(byte=BODY.index("unit_price"), path=PATH,
                                         line=2, excerpt="unit_price = 53")]
                and miss["query"] == "absent" and not miss["matches"] and not miss["hits"],
                "Wrong query response")
    else:
        require(result["page"]["text"] == BODY and not result["page"]["more"], "Incomplete page")
    stats["controller_us"] = result["observed_us"] + result["recheck_us"]
    return stats, result["revision"]


def benchmark(args, root, log):
    executables = dict(control=args.control.resolve(strict=True), trial=args.binary.resolve(strict=True))
    launcher = root/"launcher"
    subprocess.run(["g++", "-std=c++23", "-O2", SOURCE, "-o", launcher], check=True, timeout=45)
    project, home = root/"project", root/"home"
    project.mkdir()
    home.mkdir()
    env = clean_env(home)
    (project/PATH).write_text(BODY)
    help_hashes = help_text(executables, project, env)
    if args.cpu is not None:
        os.sched_setaffinity(0, {args.cpu})
    hashes = {k: sha(p) for k, p in executables.items()}
    # The same bytes on two inodes can have different resident file pages.
    # Keep both arms on the same filesystem, without concurrent mappings.
    programs = {}
    for i in range(args.copies):
        for arm, exe in executables.items():
            clone = root / f"{arm}-{i}" / "bh"
            clone.parent.mkdir(mode=0o700)
            shutil.copyfile(exe, clone)
            clone.chmod(0o500)
            require(sha(clone) == hashes[arm], "Executable copy differs")
            programs[arm, i] = clone
    record(log, dict(schema="bolt.command-cost/2" if args.copies else "bolt.command-cost/1",
                     **({"copies": args.copies} if args.copies else {}), binaries=hashes, help=help_hashes,
                     launcher=sha(SOURCE), measure=sha(Path(__file__)), kernel=platform.release(),
                     cpu=next(x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text()
                              .splitlines() if x.startswith("model name")),
                     seed=SEED, affinity=sorted(os.sched_getaffinity(0)), start=environment(),
                     cycles=args.cycles, cases=CASES, source=sha(project/PATH)))
    rng = random.Random(SEED)
    descriptors = {}
    samples = {case: {arm: [] for arm in executables} for case in CASES}
    orders = {case: [i % 2 for i in range(args.cycles)] for case in CASES}
    for order in orders.values():
        rng.shuffle(order)
    for cycle in range(args.cycles + 1):
        for case in rng.sample(list(CASES), len(CASES)):
            order = list(executables)
            if cycle and orders[case][cycle - 1]:
                order.reverse()
            for arm in order:
                copy = cycle % args.copies if args.copies else None
                binary = programs[arm, copy] if args.copies else executables[arm]
                stats, key = measure(launcher, binary, project, env, case)
                require(descriptors.setdefault(case, key) == key, f"Different {case} evidence")
                record(log, dict(cycle=cycle, case=case, arm=arm, **({"copy": copy} if args.copies else {}), **stats))
                if cycle:
                    samples[case][arm].append(stats)
        if cycle % 20 == 0:
            print(f"Completed {cycle}/{args.cycles} pairs per command", flush=True)
    require(not (root/"state").exists() and (project/PATH).read_text() == BODY
            and len(list(project.iterdir())) == 1 and not list(home.iterdir()), "Unexpected write")
    require({k: sha(p) for k, p in executables.items()} == hashes and
            all(sha(p) == hashes[k] for (k, _), p in programs.items()), "Executable changed")
    summary = {}
    for case, groups in samples.items():
        summary[case] = {}
        for arm, values in groups.items():
            result = {k: distribution([v[k] for v in values]) for k in values[0]}
            summary[case][arm] = result
            print(f"{case:9} {arm:8} {result['wall_ns']['p50']/1e6:6.3f} / "
                  f"{result['wall_ns']['p95']/1e6:6.3f} ms  "
                  f"{result['cpu_us']['p50']:5} µs CPU  {result['maxrss_kib']['p50']:5} KiB peak")
    record(log, dict(end=environment(), evidence=descriptors, summary=summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--copies", type=int, default=0,
                        help="Rotate independent executable copies per arm. The default uses each original in place.")
    options = parser.parse_args()
    require(1 <= options.cycles <= 1000, "Choose 1–1000 pairs per condition")
    require(0 <= options.copies <= min(10, options.cycles), "Choose up to 10 copies and at most one per cycle")
    with tempfile.TemporaryDirectory(prefix="bolt-commands-") as temporary, options.out.open("x") as out:
        benchmark(options, Path(temporary), out)

#!/usr/bin/env python3
"""Linux four-literal control vs windowed reader. Run from the trusted Bolt source root.

Both arms search the same generated directory in a fresh command and an existing
terminal. Audit reads the saved controls without executing either measured binary.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import resource
import sys
import tempfile
import time

ROOT = Path.cwd()
sys.path[:0] = [str(ROOT / "experiments/search"), str(ROOT / "scripts")]
import audit_directory as oracle
import bench_find_all as warm
import directory_cpu as fresh
from bench_tree import describe, digest
from check_chat import PLAIN, receive, terminal
from compare import distribution, environment, require
from search_fixtures import clean_env, record

SCHEMA = "bolt.directory-pair/1"
SEED = 912324383
CONTROL = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
VERSION = "bh 5.0.0-alpha.8"
ARMS = ("control", "candidate")
MODES = ("command", "terminal")
COUNTS = (64, 1024, 2048, 4096, 8192)
TIMES = ("wall_ns", "observed_us", "recheck_us", "user_us", "system_us", "cpu_us",
         "voluntary_switches", "forced_switches", "minor_faults")
MEMORY = ("Rss", "Pss", "Pss_Anon", "Pss_File", "Pss_Shmem", "SwapPss", "fds", "threads",
          "approx_hwm_kib")


def drivers():
    scripts = ("bench_find_all", "bench_tree", "bench_lookups", "bench_ranges", "bench_more",
               "bench_churn", "bench_residency", "check_chat", "compare", "search_fixtures")
    files = [Path(__file__), Path(fresh.__file__), Path(oracle.__file__),
             *(ROOT / "scripts" / (name + ".py") for name in scripts)]
    return {p.name: digest(p) for p in files}


def schedule(cycles):
    require(type(cycles) is int and 2 <= cycles <= 500 and not cycles % 2, "Need an even number of pairs")
    rng = random.Random(SEED)
    def balanced():
        slots = [False, True] * (cycles // 2)
        rng.shuffle(slots)
        return [bool(rng.randrange(2)), *slots]
    mode = balanced()
    reverse = {name: balanced() for name in MODES}
    for trial in range(cycles + 1):
        for name in reversed(MODES) if mode[trial] else MODES:
            for arm in reversed(ARMS) if reverse[name][trial] else ARMS:
                yield trial, name, arm


def whole(exe, folder, env, state, result):
    # The two terminal processes remain alive during every command. They do not
    # contribute to RUSAGE_CHILDREN until exit and wait after the final pair.
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    r = fresh.measure(exe, folder, env, state, result)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    r.update(cpu_us=r["user_us"] + r["system_us"],
             voluntary_switches=after.ru_nvcsw - before.ru_nvcsw,
             forced_switches=after.ru_nivcsw - before.ru_nivcsw,
             minor_faults=after.ru_minflt - before.ru_minflt)
    return r


def valid_number(x, threshold=0):
    return type(x) is int and x >= threshold


def checked(row, mode, revision, body):
    if mode == "command":
        require(set(row) == {"revision", *TIMES} and row["revision"] == revision
                and all(valid_number(row[k]) for k in TIMES)
                and min(row["wall_ns"], row["cpu_us"], row["observed_us"], row["recheck_us"]) > 0
                and row["cpu_us"] == row["system_us"] + row["user_us"]
                and 1000 * (row["observed_us"] + row["recheck_us"]) <= row["wall_ns"],
                "Bad command durations, counters or input revision")
        return {k: row[k] for k in TIMES}
    p = row["process"]
    require(set(row) == {"revision", "ns", "calls_ns", "reads", "output", "process"}
            and row["revision"] == revision[:12] and row["output"] == body
            and valid_number(row["ns"], 1) and row["calls_ns"] == [row["ns"]]
            and len(row["reads"]) == 1 and valid_number(row["reads"][0], 2 * fresh.KIB * 1024)
            and set(p) == set(MEMORY) and all(valid_number(p[k]) for k in MEMORY)
            and min(p["Pss"], p["approx_hwm_kib"], p["threads"], p["fds"]) > 0
            and p["Pss"] <= p["Rss"], "Bad terminal reply, missing recheck volume or counters")
    return dict(wall_ns=row["ns"], rchar=row["reads"][0], **p)


def summary(groups):
    result = {}
    for mode in MODES:
        s = groups[mode]
        ctrl, trial = (s[a] for a in ARMS)
        columns = {arm: {k: distribution(row[k] for row in samples) for k in samples[0]}
                   for arm, samples in s.items()}
        # Preserve pairing when reporting ratios. A million is parity.
        ratios = {k: distribution(b[k] * 1_000_000 // a[k] for a, b in zip(ctrl, trial, strict=True))
                  for k in (("wall_ns", "cpu_us") if mode == "command" else ("wall_ns", "Pss"))}
        result[mode] = dict(**columns, paired_ratio_ppm=ratios,
                            faster=sum(b["wall_ns"] < a["wall_ns"] for a, b in zip(ctrl, trial, strict=True)))
    return result


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def parse_header(h):
    n = h["files"]
    require(h["schema"] == SCHEMA and h["seed"] == SEED and n in COUNTS and type(n) is int
            and h["kib"] == fresh.KIB and h["drivers"] == drivers()
            and h["fixture"] == warm.fixture(fresh.KIB, n) and h["arch"] == "x86_64"
            and h["affinity"] == sorted(set(h["affinity"])) and len(h["affinity"]) > 0,
            "Wrong driver, controls or generated tree")
    tree = h["reference"]["revision"]
    require(re.fullmatch("[a-f0-9]{64}", tree) and
            canonical(h["reference"]) == canonical(oracle.expected(n, tree)), "Changed expected matches")
    tools = h["binaries"]
    require(set(tools) == set(ARMS) == set(h["ready_ns"])
            and tools["control"]["sha256"] == CONTROL != tools["candidate"]["sha256"]
            and all(re.fullmatch("[a-f0-9]{64}", info["sha256"]) and info["version"] == VERSION and
                    info["path_alias_warning"] is False for info in tools.values())
            and all(valid_number(elapsed, 1) for elapsed in h["ready_ns"].values()),
            "Wrong control or candidate")
    expected = warm.targets(fresh.KIB, n)
    return tree, hashlib.sha256(warm.reference(expected, expected)).hexdigest()


def series(h, rows):
    tree, body = parse_header(h)
    groups = {name: {arm: [] for arm in ARMS} for name in MODES}
    for key, row in zip(schedule(h["cycles"]), rows, strict=True):
        require(set(row) == {"trial", "mode", "arm", "sample"} and type(row["trial"]) is int
                and key == (row["trial"], row["mode"], row["arm"]), "Unexpected order")
        trial, name, arm = key
        decoded = checked(row["sample"], name, tree, body)
        if trial:
            groups[name][arm].append(decoded)
    return summary(groups)


def audit(path, binaries=None):
    require(0 < path.stat().st_size < 4 * 1024 * 1024, "Missing or oversized report")
    with path.open("rb") as source:
        lines = source.readlines()
    raw = [json.loads(line) for line in lines]
    require(all(canonical(item) == line for item, line in zip(raw, lines, strict=True)),
            "Unexpected encoding, duplicate fields or partial line")
    h, *records, end = raw
    if binaries:
        require(all(digest(exe) == h["binaries"][arm]["sha256"] for arm, exe in binaries.items()),
                "Supplied executable differs")
    aggregate = series(h, records)
    require(end["complete"] is True and end["after"]["time_ns"] >= h["before"]["time_ns"]
            and end["fixture"] == h["fixture"] and end["revision"] == h["reference"]["revision"]
            and canonical(end["summary"]) == canonical(aggregate)
            and end["sha256"] == hashlib.sha256(b"".join(lines[:-1])).hexdigest(),
            "Missing terminal record, changed observations or summary")
    return aggregate


def capture(args, paths, root, stream):
    project, home = root / "project", root / "home"
    project.mkdir()
    home.mkdir()
    env = clean_env(home)
    n = args.files
    stamp = warm.fixture(fresh.KIB, n, project)
    expected, tree_hash = fresh.reference(project, n)
    terms = warm.targets(fresh.KIB, n)
    tools = {arm: describe(exe, env, root) for arm, exe in paths.items()}
    state = root / "state"
    require(tools["control"]["sha256"] == CONTROL != tools["candidate"]["sha256"], "Wrong comparison")
    with ExitStack() as terms_open:
        peers, ready = {}, {}
        for arm, exe in paths.items():
            proc, fd, start = terms_open.enter_context(terminal(exe, root, ["chat", "-p", "--state", root / arm]))
            receive(fd, PLAIN)
            ready[arm] = time.monotonic_ns() - start
            peers[arm] = proc, fd
        h = dict(schema=SCHEMA, files=n, kib=fresh.KIB, seed=SEED, cycles=args.cycles,
                 fixture=stamp, reference=expected, binaries=tools, drivers=drivers(), ready_ns=ready,
                 arch=platform.machine(), kernel=platform.release(), affinity=sorted(os.sched_getaffinity(0)),
                 cpu=next(s.split(":")[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                          if s.startswith("model name")), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                 before=environment())
        tree, body = parse_header(h)
        record(stream, h)
        hasher = hashlib.sha256(canonical(h))
        records = []
        for trial, mode, arm in schedule(args.cycles):
            sample = (whole(paths[arm], project, env, state, expected) if mode == "command"
                      else warm.chat(*peers[arm], "group", fresh.KIB, n, terms))
            checked(sample, mode, tree, body)
            row = dict(trial=trial, mode=mode, arm=arm, sample=sample)
            record(stream, row)
            records.append(row)
            hasher.update(canonical(row))
        for _, fd in peers.values():
            require(os.write(fd, b"/exit\r") == 6, "Short terminal exit")
    require(fresh.reference(project, n) == (expected, tree_hash)
            and all(digest(exe) == tools[arm]["sha256"] for arm, exe in paths.items())
            and not any((root / name).exists() for name in (*ARMS, "state")), "Changed fixture, binaries or state")
    record(stream, dict(after=environment(), complete=True, sha256=hasher.hexdigest(),
                        fixture=stamp, revision=tree, summary=series(h, records)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control", type=Path, nargs="?")
    p.add_argument("candidate", type=Path, nargs="?")
    p.add_argument("--files", type=int, choices=COUNTS, default=8192)
    p.add_argument("--cycles", type=int, default=100)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--audit", type=Path)
    args = p.parse_args()
    if bool(args.control) != bool(args.candidate):
        p.error("Supply both executable paths or neither")
    paths = (dict(control=args.control.resolve(strict=True), candidate=args.candidate.resolve(strict=True))
             if args.control else None)
    if args.out:
        if paths is None or not __debug__ or platform.system() != "Linux":
            p.error("Capture needs Linux, both files and Python assertions")
        next(schedule(args.cycles))
        os.umask(0o077)
        with tempfile.TemporaryDirectory(prefix="bolt-directory-pair-") as d, args.out.open("x") as f:
            capture(args, paths, Path(d).resolve(), f)
    print(json.dumps(audit(args.audit or args.out, paths), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

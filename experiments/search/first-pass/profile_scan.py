#!/usr/bin/env python3
"""Where does a complete, fresh live directory search spend its time? Linux, offline."""
import argparse
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import platform
from random import Random
import re
from statistics import median
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_8192 as ref
from bench_tree import digest, fingerprint
from compare import environment, require
from search_fixtures import clean_env, record

SCHEMA = "bolt.first-search-profile/1"
REV = "452db9108fd23f0f3eb1b35a7ba6e5ccc37f2628"
KEYS = ["open", "header", "read", "hash", "screen", "matches", "end", "close", "path", "list"]
CASES = ["tree", "smaller"]
ARMS = ["usual", "timed"]
SEED = 718231


def identity():
    return {str(path.relative_to(ROOT)): digest(path) for path in (
        HERE, HERE.with_name("meter.patch"), ref.HERE, ref.LAUNCHER, *(ROOT / "scripts" / (name + ".py")
        for name in ("bench_lookups", "bench_find_all", "bench_ranges", "bench_tree", "search_fixtures")))}


def plan(count):
    rng = Random(SEED)
    for case in CASES:
        for i in range(count + 1):
            for arm in rng.sample(ARMS, 2):
                yield case, i, arm


def valid_sample(recording, timed):
    require(len(recording) == (2 if timed else 0), "Missing or extra partition")
    for i, (second, ns, costs) in enumerate(recording):
        require(second is bool(i) and type(ns) is int and ns > 0 and len(costs) == len(KEYS)
                and all(type(n) is int and n >= 0 for n in costs) and sum(costs) <= ns
                and all(costs[j] > 0 for j in (0, 1, 2, 3, 6, 7, 8, 9))
                and (costs[4] == costs[5] == 0 if second else min(costs[4:6]) > 0),
                "Wrong phase, omitted work or overlapping intervals")


def metadata(root, binaries, rounds):
    compiler = subprocess.check_output(["g++", "--version"], text=True).splitlines()[0]
    cpu = re.search(r"model name\s*:\s*([^\n]+)", Path("/proc/cpuinfo").read_text()).group(1)
    return dict(schema=SCHEMA, revision=REV, rounds=rounds, seed=SEED, phases=KEYS,
                binaries={arm: digest(path) for arm, path in binaries.items()}, inputs=identity(),
                cpu=cpu, kernel=platform.release(), arch=platform.machine(), python=platform.python_version(),
                affinity=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip(),
                compiler=compiler)


def capture(root, out, binaries, rounds):
    home, launcher = root / "home", root / "measure"
    home.mkdir()
    env = dict(clean_env(home), TMPDIR=str(root))
    subprocess.run(["g++", "-std=c++17", "-O2", ref.LAUNCHER, "-o", launcher], env=env, check=True, timeout=30)
    header = metadata(root, binaries, rounds)
    checks, ids, before = {}, {}, {}
    for case in CASES:
        project = root / case
        project.mkdir()
        ids[case] = ref.fixture(*ref.CASES[case], project)
        before[case] = fingerprint(project)
        args, _, check, _ = ref.want(case, {"rg": "unused"}, root / "state", project)
        checks[case] = args, check
    record(out, dict(**header, fixtures=ids, trees=before, start=environment()))
    references = {}
    for case, trial, arm in plan(rounds):
        project = root / case
        args, check = checks[case]
        p = subprocess.run([launcher, binaries[arm], *args], cwd=project, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
        require(p.returncode == 0, f"Failed child {case} {trial} {arm} {p.stderr[:200]!r}")
        result = check(p.stdout)
        lines = list(map(json.loads, p.stderr.splitlines()))
        require(lines, "Missing OS summary")
        cost = lines.pop()
        valid_sample(lines, arm == "timed")
        visits = [result.pop("observed_us"), result.pop("recheck_us")]
        require(result == references.setdefault(case, result), "Changed revision or results")
        record(out, dict(case=case, trial=trial, arm=arm, revision=result["revision"],
                         visits=visits, phases=lines, cost=cost))
    after = {case: fingerprint(root / case) for case in CASES}
    require(after == before and metadata(root, binaries, rounds) == header, "Changed inputs")
    out.flush()
    record(out, dict(trees=after, end=environment(), sha256=digest(Path(out.name))))


def pair_ms(ns):
    ranked = sorted(ns)
    return [round(value / 1e6, 3) for value in (median(ranked), ranked[ceil(len(ranked) * .95) - 1])]


def summary(data):
    return dict(wall_ms=pair_ms(r["cost"]["wall_ns"] for r in data),
                cpu_ms=pair_ms(r["cost"]["cpu_us"] * 1000 for r in data),
                peak_kib=median(r["cost"]["maxrss_kib"] for r in data),
                visits_ms=[pair_ms(r["visits"][i] * 1000 for r in data) for i in [0, 1]])


def audit(path):
    require(0 < path.stat().st_size <= 8_000_000, "Unexpected record size")
    raw = path.read_bytes().splitlines(keepends=True)
    head, *samples, tail = map(json.loads, raw)
    n = head["rounds"]
    require(head["schema"] == SCHEMA and head["revision"] == REV and head["seed"] == SEED
            and head["phases"] == KEYS and head["inputs"] == identity()
            and type(n) is int and 1 <= n <= 500 and len(head["affinity"]) == 1
            and set(head["binaries"]) == set(ARMS) and len(set(head["binaries"].values())) == 2
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in head["binaries"].values())
            and head["fixtures"] == {case: ref.fixture(*ref.CASES[case]) for case in CASES}
            and head["trees"] == tail["trees"] and set(head["trees"]) == set(CASES)
            and head["start"] and tail["end"] and tail["sha256"] == sha256(b"".join(raw[:-1])).hexdigest(),
            "Unrecognized inputs or incomplete capture")
    revisions, groups = {}, {(case, arm): [] for case in CASES for arm in ARMS}
    for row, (case, trial, arm) in zip(samples, plan(n), strict=True):
        require((row["case"], row["trial"], row["arm"]) == (case, trial, arm)
                and re.fullmatch("[0-9a-f]{64}", row["revision"])
                and revisions.setdefault(case, row["revision"]) == row["revision"]
                and len(row["visits"]) == 2 and min(row["visits"]) > 0
                and all(type(row["cost"][k]) is int and row["cost"][k] > 0
                        for k in ("wall_ns", "cpu_us", "maxrss_kib")), "Invalid sample")
        valid_sample(row["phases"], arm == "timed")
        require(sum(phase[1] for phase in row["phases"]) <= row["cost"]["wall_ns"], "Overrun")
        if trial:
            groups[case, arm].append(row)
    report = {}
    for case in CASES:
        usual, timed = [groups[case, arm] for arm in ARMS]
        ratios = [b["cost"]["wall_ns"] / a["cost"]["wall_ns"] for a, b in zip(usual, timed, strict=True)]
        stages = {key: [pair_ms(r["phases"][p][2][i] for r in timed) for p in (0, 1)]
                  for i, key in enumerate(KEYS)}
        report[case] = dict(rounds=n, usual=summary(usual), timed=summary(timed),
                            paired_median_ratio=round(median(ratios), 4), phases=stages)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["usual", "timed", "capture", "audit"]:
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    args = parser.parse_args()
    if not args.audit:
        require(args.capture and args.usual and args.timed and 1 <= args.rounds <= 500
                and len(os.sched_getaffinity(0)) == 1, "Select both builds, a new capture and one CPU")
        binaries = {k: getattr(args, k).resolve(strict=True) for k in ARMS}
        with tempfile.TemporaryDirectory(prefix="bolt-components-") as d, args.capture.open("x") as out:
            capture(Path(d), out, binaries, args.rounds)
    print(json.dumps(audit(args.audit or args.capture), indent=2, sort_keys=True))

#!/usr/bin/env python3
"""Compare fresh offline and live local readiness with account lookup disabled.

The live probe only asks the local engine about the profile and installed
image. No VM, model, project or network service is required for readback.
"""
import argparse
import json
from pathlib import Path
import platform
import random
import re
import statistics
import subprocess
import tempfile

from compare import environment, require, sha
from search_fixtures import clean_env, describe, record

SCHEMA = "bolt.engine-probe/1"
ARMS = ("control", "trial")
SEED = 983014
HERE = Path(__file__).resolve()
LAUNCHER = HERE.with_name("measure_child.cpp")
IMAGE = "sha256:76f580fd5647c763898ef52218a465a8bad1916a9db7d72a4ccaa8445c7c4e4f"


def order(count):
    rng = random.Random(SEED)
    for cycle in range(count + 1):  # zero is a complete warm-up pair
        for live in rng.sample((False, True), 2):
            for arm in rng.sample(ARMS, 2):
                yield cycle, live, arm


def checked(result, live):
    require(result.get("host") == "linux-x86_64" and result.get("login") == "implicit account lookup excluded"
            and result.get("inference") is False and result.get("entitlement") == "unknown"
            and result.get("host_apply") is False and result.get("codex_required") is False
            and result.get("guest_profile") == "linux-amd64/qemu-checkpoint/1"
            and result.get("image") == IMAGE
            and result.get("guest") == ("local profile matched" if live else "not probed"),
            "Readiness did not establish the intended local result")
    return {k: v for k, v in result.items() if k not in {"version", "host_memory"}}


def result(stdout, exit_code, live):
    # Doctor is a standalone readiness event. It never acquires a task ID.
    event, = map(json.loads, stdout.splitlines())
    require(event["schema"] == "bolt.event/1" and event["seq"] == 1
            and event["event"] == "terminal" and "task" not in event
            and event["exit"] == exit_code == 0 and event["status"] == "answered",
            "The readiness command failed")
    return checked(event["result"], live)


def run(args):
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "Linux x86-64 only")
    programs = {key: getattr(args, key).resolve(strict=True) for key in ARMS}
    with tempfile.TemporaryDirectory(prefix="bolt-engine-stats-") as work, args.out.open("x") as out:
        root = Path(work)
        launcher = root/"wait"
        home = root/"home"
        home.mkdir(mode=0o700)
        env = dict(clean_env(home), CI="1")
        subprocess.run(["g++", "-std=c++23", "-O2", LAUNCHER, "-o", launcher],
                       cwd=root, env=env, check=True, timeout=60)
        tools = {k: describe(value, env) for k, value in programs.items()}
        cpu = next(s.partition(":")[2].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                   if s.startswith("model name"))
        record(out, dict(schema=SCHEMA, cycles=args.cycles, seed=SEED, binaries=tools, driver=sha(HERE),
                         launcher=sha(LAUNCHER), host=platform.platform(), cpu=cpu,
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), before=environment()))
        for cycle, live, name in order(args.cycles):
            cmd = [launcher, programs[name], "--bare", "--json", "doctor"]
            if live:
                cmd.append("--live")
            trial = dict(cycle=cycle, live=live, arm=name)
            try:
                p = subprocess.run(cmd, stdin=subprocess.DEVNULL, cwd=root, env=env,
                                   capture_output=True, timeout=25)
                trial.update(result=result(p.stdout, p.returncode, live), **json.loads(p.stderr))
            except Exception as exc:
                record(out, dict(trial, error=type(exc).__name__))
                raise
            record(out, trial)
        require(all(sha(programs[a]) == tools[a]["sha256"] for a in ARMS), "Binary changed")
        record(out, dict(after=environment()))


def summary(values):
    return statistics.median(values), sorted(values)[(95*len(values)-1)//100]


def audit(path):
    head, *rows, end = map(json.loads, path.read_text().splitlines())
    n = head["cycles"]
    require(head["schema"] == SCHEMA and head["seed"] == SEED and type(n) is int and 1 <= n <= 1000
            and len(rows) == 4*(n+1) and "before" in head and "after" in end, "Incomplete benchmark")
    hashes = [head["binaries"][a]["sha256"] for a in ARMS]
    require(hashes[0] != hashes[1] and all(re.fullmatch(r"[a-f0-9]{64}", h)
            for h in [*hashes, head["driver"], head["launcher"]]), "Unbound comparison")
    results, samples = {}, {}
    for row, (cycle, live, name) in zip(rows, order(n), strict=True):
        require(type(row["cycle"]) is int and row["cycle"] == cycle and row["live"] is live
                and row["arm"] == name and "error" not in row, "Missing, reordered or failed trial")
        out = checked(row["result"], live)
        require(results.setdefault(live, out) == out, "Inconsistent readiness")
        for key in ("wall_ns", "cpu_us", "maxrss_kib", "minor_faults",
                    "voluntary_switches", "forced_switches"):
            require(type(row[key]) is int and row[key] >= 0, "Invalid counters")
        require(row["wall_ns"] and row["maxrss_kib"], "Missing sample")
        if cycle:
            samples.setdefault((live, name), []).append(row)
    require({k: v for k, v in results[True].items() if k != "guest"} ==
            {k: v for k, v in results[False].items() if k != "guest"}, "Unexpected profile drift")
    for live in (False, True):
        left, right = (samples[live, arm] for arm in ARMS)
        wins = sum(b["wall_ns"] < a["wall_ns"] for a, b in zip(left, right, strict=True))
        print("live" if live else "offline", "trial faster", wins, "/", n)
        for key, scale in (("wall_ns", 1e6), ("cpu_us", 1000), ("maxrss_kib", 1)):
            values = [summary([r[key]/scale for r in side]) for side in (left, right)]
            print(key if scale == 1 else key.split("_")[0]+"_ms", "p50 p95",
                  *(tuple(round(x, 3) for x in pair) for pair in values))
    return samples


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--control", type=Path)
    p.add_argument("--trial", type=Path)
    p.add_argument("--cycles", type=int, default=100)
    p.add_argument("--live", action="store_true", help="Probe the local engine and image")
    p.add_argument("--out", type=Path)
    p.add_argument("--audit", type=Path)
    args = p.parse_args()
    if args.audit:
        if args.control or args.trial or args.out or args.live:
            p.error("--audit uses only the saved file")
        audit(args.audit)
        return
    if not (args.live and args.trial and args.control and args.out and 1 <= args.cycles <= 1000):
        p.error("Use --live --control A --trial B --out FILE and 1 to 1000 cycles, or --audit FILE")
    run(args)
    audit(args.out)


if __name__ == "__main__":
    main()

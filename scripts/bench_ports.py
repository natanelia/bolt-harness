#!/usr/bin/env python3
"""Compare two standalone Bolt executables on generated, read-only projects.

No real checkout, tools, provider or user credentials participate. A trial
includes startup and both source passes. Keep failures in the measurements.
"""
import argparse
from functools import cache
from dataclasses import dataclass
import json
import math
from pathlib import Path
import platform
import random
import re
import statistics
import subprocess
import tempfile
import time

import bench_paths as paths
import bench_ranges as ranges
import bench_tree as tree
from package import require, sha
from search_fixtures import clean_env, describe, environment, record

SCHEMA = "bolt.port-scan/1"
SEED = 47165
ARMS = ("rust", "clever")
MEASURES = ("wall_ns", "cpu_us", "maxrss_kib", "minor_faults", "voluntary_switches", "forced_switches")
CASES = ("version", "files", "literals", "sparse_1m", "sparse_8m")
DRIVER = Path(__file__).resolve()
LAUNCH = DRIVER.with_name("measure_child.cpp")


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


@dataclass
class Case:
    name: str
    cwd: Path
    args: list
    reference: list
    files: int
    size: int

    def describe(self):
        return dict(name=self.name, args=self.args, expected=digest(self.reference),
                    files=self.files, size=self.size)


def prepare(root):
    source = root/"sources"
    source.mkdir()
    listing = source/"names"
    names = []
    for name, included in paths.names(1024, 64):
        full = listing/name
        full.parent.mkdir(exist_ok=True, parents=True)
        full.write_bytes(b"pass\n")
        if included:
            names.append(name)
    search = source/"code"
    search.mkdir()
    expected = tree.build(search, 1024, 512)
    cases = [
        Case("version", listing, ["--version"], [], 0, 0),
        Case("files", listing, ["--json","files","--context",".","--glob",paths.GLOB,
                               "--limit","64"], names, 64, 0),
        Case("literals", search, ["--json","search","--context",".",*tree.QUERIES], expected,1024,524288),
    ]
    for mib in (1,8):
        n = mib*1048576
        directory = source/f"read-{mib}"
        directory.mkdir()
        with (directory/ranges.FILE).open("xb") as f:
            for i in range(1,n//ranges.WIDTH+1):
                f.write(ranges.source(i).encode("ascii"))
        blocks = ranges.selections(mib*1024)
        selection = ",".join(f"{a}-{b}" for a,b in blocks)
        reference = [(ranges.FILE,a,b,(a-1)*ranges.WIDTH,b*ranges.WIDTH,ranges.reference([(a,b)]))
                     for a,b in blocks]
        cases.append(Case(f"sparse_{mib}m",directory,["--json","read",ranges.FILE,"--lines",selection],
                          reference,1,n))
    return cases


def judge(case, result):
    """Check expected work independently, then compare the full untimed JSON between arms."""
    if result["host_changes"] is not False or result["model_calls"] != 0 or result["files"] != case.files:
        return False
    if case.name == "files":
        return (result["schema"] == "bolt.files/1" and result["paths"] == case.reference and
                result["scope"] == "." and result["globs"] == [paths.GLOB] and result["omitted"] == 960
                and result["offset"] == 0 and result["next_offset"] == case.files and result["more"] is False
                and result["view"] == "names and identities, rechecked" and result["source_bytes"] == 0
                and result["contents_checked"] is False)
    if (result["schema"] != "bolt.scan/1" or result["bytes"] != case.size or
            result["view"] != "live, rechecked" or result["omitted"] != 0):
        return False
    if case.name == "literals":
        groups = result["results"]
        if [g["query"] for g in groups] != list(tree.QUERIES):
            return False
        rows = []
        for g in groups:
            if g["truncated"] is not False or g["matches"] != len(g["hits"]):
                return False
            for hit in g["hits"]:
                if not hit["excerpt"].startswith(g["query"]):
                    return False
                rows.append((g["query"],hit["path"],hit["line"],hit["byte"]))
        return result["scope"] == "." and result["directory"] is True and sorted(rows) == case.reference
    rows = [(r["path"],r["start"],r["end"],r["offset"],r["next_offset"],r["text"]) for r in result["ranges"]]
    return result["scope"] == ranges.FILE and result["directory"] is False and rows == case.reference


def parse(case, body, version):
    if case.name == "version":
        return body == (version+"\n").encode() and version.startswith("bh "), digest({"command":"version"}), None
    [event] = map(json.loads, body.splitlines())
    require(event["schema"] == "bolt.event/1" and event["seq"] == 1 and event["event"] == "terminal"
            and event["status"] == "answered" and event["exit"] == 0, "Missing terminal")
    r = event["result"]
    for field in ["observed_us","recheck_us"]:
        timing = r.pop(field)
        require(type(timing) is int and timing >= 0, "Missing pass timing")
    require(re.fullmatch("[0-9a-f]{64}",r["revision"]),"Missing revision")
    return judge(case, r),digest(r),r["revision"]


def run(launcher, binary, case, env, version):
    started = time.monotonic_ns()
    try:
        proc = subprocess.run([launcher, binary, *case.args], cwd=case.cwd, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=25)
    except subprocess.TimeoutExpired:
        return dict(exit=None, passed=False, result=None, revision=None, measurements=None,
                    failure="timeout",watch_ns=time.monotonic_ns()-started)
    result = revision = failure = measures = None
    passed = False
    try:
        m = json.loads(proc.stderr)
        require(set(m) == set(MEASURES) and all(type(v) is int and v >= 0 for v in m.values()) and
                min(m["wall_ns"],m["maxrss_kib"]) > 0,"Invalid counters")
        measures = m
        failure = "command"
        if proc.returncode == 0:
            passed, result, revision = parse(case,proc.stdout,version)
            failure = None if passed else "different output"
    except (ValueError,UnicodeError,TypeError,KeyError,IndexError):
        failure = "missing counters" if measures is None else "invalid output"
    return dict(exit=proc.returncode,passed=passed,result=result,revision=revision,measurements=measures,
                failure=failure,watch_ns=time.monotonic_ns()-started)


def sequence(count):
    rng = random.Random(SEED)
    order = {name:rng.randrange(2) for name in CASES}
    for i in range(count+1):
        for name in rng.sample(CASES,len(CASES)):
            for arm in (ARMS if (order[name] + i) % 2 else ARMS[::-1]):
                yield i, name, arm


def measure(args):
    binaries = {a: getattr(args,a).resolve(strict=True) for a in ARMS}
    with tempfile.TemporaryDirectory(dir=args.work, prefix="bolt-ports-") as tmp, args.out.open("x") as out:
        root = Path(tmp).resolve()
        launcher = root/"wait"
        home = root/"home"
        home.mkdir()
        env = clean_env(home)
        subprocess.run(["g++","-std=c++23","-O2",LAUNCH,"-o",launcher], check=True, timeout=60)
        tools = {a:dict(describe(p,env),bytes=p.stat().st_size,revision=getattr(args,a+"_revision"))
                 for a,p in binaries.items()}
        cases = {w.name:w for w in prepare(root)}
        before = tree.fingerprint(root/"sources")
        h = dict(schema=SCHEMA, driver=tree.digest(DRIVER), launcher=tree.digest(LAUNCH),
                 fixture=before,seed=SEED, samples=args.samples, tools=tools,
                 cases=[case.describe() for case in cases.values()], started_ns=time.time_ns(),
                 machine=platform.machine(),system=platform.system(),kernel=platform.release(),
                 quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                 cpu=next(l.split(":",1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                          if l.startswith("model name")), environment=environment())
        record(out,h)
        progress = 0
        for i,name,arm in sequence(args.samples):
            row = run(launcher,binaries[arm],cases[name],env,tools[arm]["version"])
            record(out,dict(pair=i,workload=name,arm=arm,**row))
            if i == 0 and not row["passed"]:
                print("Warm-up failed",name,arm,row["failure"],row["exit"],flush=True)
            elif i and i % 10 == 0 and progress != i:
                progress = i
                print("Measuring pair",i,"of",args.samples,flush=True)
        unchanged = (before == tree.fingerprint(root/"sources") and not any(home.iterdir()) and
                     all(tree.digest(p) == tools[a]["sha256"] for a,p in binaries.items()))
        record(out,dict(finished_ns=time.time_ns(), unchanged=unchanged, environment=environment()))


def percentile(values, rank):
    return sorted(values)[math.ceil(len(values)*rank/100)-1]


def summary(rows):
    result = {}
    for name in CASES:
        group = [r for r in rows if r["workload"] == name]
        ok = all(r["passed"] for r in group) and len({(r["result"], r["revision"]) for r in group}) == 1
        out = dict(pairs=len(group)//2-1, equivalent=ok)
        result[name] = out
        for arm in ARMS:
            selected = [r for r in group if r["arm"] == arm]
            out[arm] = dict(failures=sum(not r["passed"] for r in selected))
            if not ok:
                continue
            samples = [r["measurements"] for r in selected if r["pair"]]
            for key in ("wall_ns","cpu_us","maxrss_kib"):
                values = [s[key] for s in samples]
                out[arm][key] = dict(median=statistics.median(values),p95=percentile(values,95),
                                     maximum=max(values))
    return result


@cache
def inventory():
    # Reconstruct the authoritative inputs without running either CLI.
    with tempfile.TemporaryDirectory(prefix="bolt-audit-") as tmp:
        return [c.describe() for c in prepare(Path(tmp))]


def audit(path):
    h, *rows, end = map(json.loads,path.read_bytes().splitlines())
    count = h["samples"]
    require(h["schema"] == SCHEMA and h["seed"] == SEED and type(count) is int and 1 <= count <= 1000 and
            0 < h["started_ns"] < end["finished_ns"] and end["unchanged"] is True and
            h["cases"] == inventory() and
            all(re.fullmatch("[a-f0-9]{64}", h[key]) for key in ("driver", "launcher", "fixture")) and h["system"] == "Linux" and
            set(h["tools"]) == set(ARMS) and h["tools"]["rust"]["sha256"] != h["tools"]["clever"]["sha256"]
            and all(re.fullmatch("[a-f0-9]{40}",v["revision"]) and re.fullmatch("[a-f0-9]{64}",v["sha256"])
                    and v["bytes"] > 0 and v["version"].startswith("bh ") for v in h["tools"].values()),
            "Wrong platform, build, workload or source change")
    require([(r["pair"],r["workload"],r["arm"]) for r in rows] == list(sequence(count)),
            "Lost sample or different execution order")
    for r in rows:
        m = r["measurements"]
        require(m is None or (set(m) == set(MEASURES) and all(type(v) is int and v >= 0 for v in m.values())
                               and min(m["wall_ns"],m["maxrss_kib"]) > 0), "Invalid counters")
        require(type(r["watch_ns"]) is int and r["watch_ns"] > 0 and type(r["passed"]) is bool and
                r["failure"] in (None, "command", "different output", "timeout", "missing counters", "invalid output") and
                (r["passed"] == (r["failure"] is None)) and (not r["passed"] or
                 (type(r["exit"]) is int and r["exit"] == 0 and m and re.fullmatch("[a-f0-9]{64}",r["result"]) and
                  (r["revision"] is None and r["result"] == digest({"command":"version"})
                   if r["workload"]=="version" else
                   re.fullmatch("[a-f0-9]{64}",r["revision"] or "")))), "Inconsistent measurement")
    return h, summary(rows)


def show(path):
    h,result = audit(path)
    print("Linux",h["machine"],"warm pairs",h["samples"],"plus one warm-up. Median / p95 ms, median peak KiB")
    for name,values in result.items():
        if not values["equivalent"]:
            print(name,"excluded",values)
            continue
        print(name,*[f"{a} {values[a]['wall_ns']['median']/1e6:.3f} / "
                     f"{values[a]['wall_ns']['p95']/1e6:.3f} ms, {values[a]['maxrss_kib']['median']:.0f}"
                     for a in ARMS])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust",type=Path)
    parser.add_argument("--clever",type=Path)
    parser.add_argument("--rust-revision")
    parser.add_argument("--clever-revision")
    parser.add_argument("--samples",type=int,default=1)
    parser.add_argument("--work",type=Path)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--audit",type=Path)
    args = parser.parse_args()
    if args.audit:
        show(args.audit)
        return
    if not (args.out and args.clever and args.rust and 1 <= args.samples <= 1000 and
            all(re.fullmatch("[a-f0-9]{40}",getattr(args,a+"_revision") or "") for a in ARMS)):
        parser.error("Choose two binaries, full source revisions, 1–1000 pairs and a fresh output path")
    measure(args)
    show(args.out)


if __name__ == "__main__":
    main()

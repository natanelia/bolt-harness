#!/usr/bin/env python3
"""Interleaved complete private repairs, including repeated directory and byte checks."""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import tempfile

from bench_tree import describe, digest, fingerprint
from check_evidence import digest as framed
from compare import distribution, environment, require, terminal
from search_fixtures import clean_env, record


SEED = 840559
PATTERN = "support/**/focus_*.ts"
EDIT = b'{"op":"change","base":"r0","edits":[{"span":"s1","old":"Grey","new":"Gray"}]}\n'
FIELDS = ("wall_ns", "cpu_us", "maxrss_kib", "pss_sample_kib", "first_eligible_us", "controller_us")


def check_identity(identity):
    # A shared false green is still a failure. Construct both digests independently.
    patch = ("--- a/label.ts\n+++ b/label.ts\n@@ -1,2 +1,2 @@\n"
             "-export const label = 'Grey';\n+export const label = 'Gray';\n export const saved = 42;\n")
    def observations(values):
        data = dict(error=None, line=None, rows=[dict(id=i, kind="return", value=v, after=[])
                                                 for i, v in enumerate(values)])
        return framed("bolt.observations/1", json.dumps(data, separators=(",",":")).encode())
    require(identity["patch"] == framed("bolt.patch/1", json.dumps(patch).encode())
            and identity["observed"] == [observations([1,0,1,1]), observations([0,1,1,1])]
            and identity["base"] != identity["candidate"], "Different repair or checks")


def fixture(root, filtered):
    project = root / "repo"
    project.mkdir()
    (project / "label.ts").write_bytes(b"export const label = 'Grey';\nexport const saved = 42;\n")
    paths = ["label.ts"]
    count = 8192 if filtered else 60
    for n in range(count):
        use = not filtered or n % 256 == 0
        file = ("focus_" if use else "detail_") + f"{n:05}.ts"
        path = project / "support" / f"pkg{n // (256 if filtered else 10):03}" / file
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(f"export const detail = {n};\n".encode())
        if use:
            paths.append(path.relative_to(project).as_posix())
    contract = dict(kind="text", cases=[
        dict(name="remove Grey", path="label.ts", literal="Grey", before=1, after=0),
        dict(name="use Gray", path="label.ts", literal="Gray", before=0, after=1),
        dict(name="keep data", path="label.ts", literal="saved = 42", before=1, after=1),
        dict(name="preserve neighbor", path=paths[-1], literal="const detail", before=1, after=1)
    ])
    (root/"checks.json").write_text(json.dumps(contract))
    return project, paths, count+1


def exercise(launcher, binary, root, project, paths, filtered, env):
    options = ["--glob", PATTERN] if filtered else []
    argv = [launcher, binary, "--json", "--state", root/"history", "fix", "Use Gray",
            "--provider", "session", "--file", "label.ts", "--focus", "label.ts",
            "--contract", root/"checks.json", "--context", "support", *options]
    proc = subprocess.run(argv, input=EDIT, cwd=project, env=env, capture_output=True, timeout=25)
    require(proc.returncode == 0, f"Repair failed {proc.returncode}: {proc.stdout[-600:]!r}")
    stats = json.loads(proc.stderr)
    events = terminal(proc.stdout)
    receipt = events[-1]["receipt"]
    usage = receipt["usage"]
    require(events[-1]["exit"] == 0 and receipt["status"] == "verified"
            and receipt["provider"] == "session" and usage["checks"] == 2
            and usage["decisions"] == usage["edits"] == 1 and usage["guest_attempts"] == 0
            and not receipt["host_changes"] and not receipt["unresolved_effects"], "Different task")
    require([entry["path"] for entry in receipt["scope"]] == paths, "Different approved files")
    require(0 < receipt["first_eligible_us"] <= receipt["elapsed_us"] <= stats["wall_ns"] // 1000
            and stats["maxrss_kib"] > 0 and stats["cpu_us"] > 0, "Missing counters")
    grades = [row["data"] for row in events if row.get("operation") == "evidence"]
    require(grades == [receipt["before"], receipt["after"]] and all(
        g["passed"] == g["total"] == 4 and g["baseline"] == (i == 0) and not g["skips"]
        for i, g in enumerate(grades)), "Missing checks")
    identity = dict(base=receipt["base"], candidate=receipt["candidate"], patch=receipt["patch_digest"],
                    observed=[g["observed_digest"] for g in grades])
    check_identity(identity)
    stats.update(pss_sample_kib=receipt["memory"]["controller_pss_peak_sample_kib"],
                 first_eligible_us=receipt["first_eligible_us"], controller_us=receipt["elapsed_us"])
    return identity, stats


def summarize(rows):
    return {k: {field: distribution(r[field] for r in data) for field in FIELDS}
            for k, data in rows.items()}


def audit(path):
    header, identity, *samples, footer = map(json.loads, path.read_bytes().splitlines())
    n = header["cycles"]
    require(header["schema"] == "bolt.seal-lab/1" and header["seed"] == SEED and 1 <= n <= 200
            and header["warmups"] == 1 and header["script"] == digest(Path(__file__))
            and header["launcher"] == digest(Path(__file__).with_name("measure_child.cpp"))
            and len(samples) == 2*(n+1) and footer["host_changed"] is False, "Incomplete capture")
    filtered = header["filtered"]
    require((header["total"], header["approved"], header["pattern"])
            == ((8193,33,PATTERN) if filtered else (61,61,None)), "Unknown fixture")
    check_identity(identity["expected"])
    rows = {k: [] for k in ("control", "bolt")}
    order = random.Random(SEED)
    for j, trial in enumerate(range(n + 1)):
        for row, arm in zip(samples[2*j:2*j+2],order.sample(list(rows),2),strict=True):
            require(row["arm"] == arm and row["trial"] == trial
                    and all(type(row[key]) is int and row[key] > 0 for key in FIELDS)
                    and row["first_eligible_us"] <= row["controller_us"] <= row["wall_ns"]//1000,
                    "Missing or out of order trial")
            if trial:
                rows[arm].append(row)
    require(footer["summary"] == summarize(rows), "Summary differs from samples")
    return rows


def benchmark(args, root, log):
    filtered = not args.unfiltered
    project, paths, count = fixture(root, filtered)
    before = fingerprint(project)
    home = root/"home"
    home.mkdir()
    env = clean_env(home)
    binaries = {k: getattr(args, k).resolve(strict=True) for k in ("control", "bolt")}
    launcher = root/"measure"
    source = Path(__file__).with_name("measure_child.cpp")
    subprocess.run(["g++", "-std=c++23", "-O2", source, "-o", launcher], check=True, timeout=60)
    host = dict(kernel=platform.release(), arch=platform.machine(), cpus=os.cpu_count(),
                cpu=next(s.split(":", 1)[-1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                         if s.startswith("model name")))
    record(log, dict(schema="bolt.seal-lab/1", seed=SEED, cycles=args.cycles, script=digest(Path(__file__)),
                     launcher=digest(source), filtered=filtered, total=count, approved=len(paths),
                     pattern=PATTERN if filtered else None, warmups=1, environment=environment(), host=host,
                     binaries={k: describe(p, env, root) for k, p in binaries.items()}))
    rows = {k: [] for k in binaries}
    order = random.Random(SEED)
    reference = None
    for trial in range(args.cycles + 1):
        for arm in order.sample(list(binaries), len(binaries)):
            identity, stats = exercise(launcher, binaries[arm], root, project, paths, filtered, env)
            if reference is None:
                reference = identity
                record(log, dict(expected=reference))
            require(reference == identity, "Artifact or grade changed")
            if trial:
                rows[arm].append(stats)
            record(log, dict(arm=arm, trial=trial, **stats))
        if trial and trial % 10 == 0:
            print(f"Verified {trial}/{args.cycles} pairs", flush=True)
    require(before == fingerprint(project), "Project changed")
    summary = summarize(rows)
    record(log, dict(summary=summary, environment=environment(), host_changed=False))
    for key, row in summary.items():
        print(key, "median", row["wall_ns"]["p50"]/1e6, "ms, p95", row["wall_ns"]["p95"]/1e6,
              "ms, RSS", row["maxrss_kib"]["p50"], "KiB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bolt", type=Path)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--cycles", type=int, default=5, help="5 quick pairs, 100 for a full condition")
    parser.add_argument("--unfiltered", action="store_true", help="Select all 61 files in a smaller tree")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.cycles <= 200:
        parser.error("--cycles must be in 1..200")
    with tempfile.TemporaryDirectory(prefix="bolt-seal-lab-") as temp, args.out.open("x") as out:
        benchmark(args, Path(temp), out)
    audit(args.out)

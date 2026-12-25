#!/usr/bin/env python3
"""Attribute an offline CLI rebuild to rustc passes on an installed nightly.

Runs the selected trusted revision in a new temporary directory. Only the
final binary receives the diagnostic flags. Pass intervals can overlap.
"""
import argparse
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

import bench_build as lab
from package import command, require, sha, source_fingerprint
from search_fixtures import record

SCHEMA = "bolt.rustc-passes/1"
PASSES = ("macro_expand_crate", "type_check_crate", "MIR_checking", "codegen_crate",
          "LLVM_passes", "run_linker", "total")


def flags(workers):
    base = ["-Zunstable-options", "-Ztime-passes", "-Ztime-passes-format=json"]
    return base + ([f"--jobs-frontend={workers}"] if workers else [])


def intervals(rows):
    selected = {}
    for row in rows:
        name, duration = row["pass"], row["time"]
        require(isinstance(name, str) and math.isfinite(duration) and duration >= 0,
                "Invalid compiler interval")
        if name in PASSES:
            require(name not in selected, "Multiple rustc samples for one stage")
            selected[name] = duration
    require(selected.keys() == set(PASSES) and rows[-1]["pass"] == "total" and
            max(selected.values()) == selected["total"] > 0, "Incomplete compiler timing")
    return selected


def measure(source, env, jobs, workers, title, fingerprint, initial):
    args = ["cargo", "rustc", "--bin", "bh", "--profile", "quick", "--locked", "--offline",
            "-j", str(jobs), "--message-format=json", "--", *flags(workers)]
    start = time.perf_counter_ns()
    proc = subprocess.run(args, env=env, cwd=source, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=1800)
    elapsed = time.perf_counter_ns() - start
    require(not proc.returncode, proc.stderr.decode(errors="replace")[-1000:])
    passes = [json.loads(line[6:]) for line in proc.stderr.splitlines() if line.startswith(b"time: ")]
    intervals(passes)
    lines = proc.stdout.decode().splitlines()
    messages = [json.loads(line) for line in lines if line.startswith("{")]
    built = [m for m in messages if m["reason"] == "compiler-artifact" and not m["fresh"]]
    exe, = (m for m in built if m["target"]["kind"] == ["bin"] and m["target"]["name"] == "bh")
    require(initial or len(built) == 1, "Unexpected dependencies recompiled during an edit")
    result = lab.check_result("build", source, env, title, fingerprint, lines, messages, exe)
    return dict(passes=passes, wall_ns=elapsed, built=len(built), **result)


def collect(args):
    revision = command("git", "rev-parse", "--verify", f"{args.revision}^{{commit}}")
    rustc = command("rustc", "-vV")
    require("-nightly" in rustc, "Select an installed nightly using RUSTUP_TOOLCHAIN")
    arms = [0, args.workers]
    with tempfile.TemporaryDirectory(dir=args.work, prefix="bh-passes-") as tmp, args.out.open("x") as output:
        root = Path(tmp).resolve()
        source = lab.capture(revision, root)
        data = lab.contents(source)
        path = source/lab.CONTROLLER
        original = data[lab.CONTROLLER]
        require(original.count(lab.DIAGNOSTIC.encode()) == 1, "Unexpected controller fixture")
        path.chmod(0o600)
        record(output, dict(schema=SCHEMA, driver=sha(Path(__file__).read_bytes()), revision=revision,
                            source=source_fingerprint(data), jobs=args.jobs, compiler=rustc,
                            cargo=command("cargo", "-V"), edits=args.edits, workers=args.workers,
                            flags=[flags(arm) for arm in arms]))
        last = 0
        for phase, i, arm in lab.sequence(arms, args.edits):
            if phase == "unchanged":
                continue  # Do not attribute replayed Cargo diagnostics to fresh work.
            title = lab.title_for(i, lab.DIAGNOSTIC) if i else lab.DIAGNOSTIC
            if last != i:
                data[lab.CONTROLLER] = original.replace(lab.DIAGNOSTIC.encode(), title.encode())
                path.write_bytes(data[lab.CONTROLLER])
                last = i
            fingerprint = source_fingerprint(data)
            env = lab.build_env("quick", root/f"target-{arm}")
            row = measure(source, env, args.jobs, arm, title, fingerprint, i == 0)
            record(output, dict(frontend=arm, edit=i, fingerprint=fingerprint, **row))
            print(arm or "default", phase, i, round(row["wall_ns"]/1e9, 3), "s", flush=True)
        require(lab.contents(source) == data, "Build modified its sources")
        record(output, dict(complete=True))


def audit(path):
    header, *rows, end = map(json.loads, path.read_bytes().splitlines())
    arms = [0, header["workers"]]
    n = header["edits"]
    require(header["schema"] == SCHEMA and 1 <= n <= 100 and 1 <= arms[1] <= header["jobs"] <= 64
            and "-nightly" in header["compiler"] and header["flags"] == [flags(a) for a in arms]
            and re.fullmatch("[a-f0-9]{40}", header["revision"]) and end == dict(complete=True)
            and [(r["edit"], r["frontend"]) for r in rows] ==
            [(i, a) for p, i, a in lab.sequence(arms, n) if p != "unchanged"],
            "Unexpected compiler comparison")
    roots = {0: header["source"]}
    versions = set()
    samples = {a: [] for a in arms}
    for row in rows:
        i = row["edit"]
        version, root = row["version"], row["fingerprint"]
        stages = intervals(row["passes"])
        require(roots.setdefault(i, root) == root and re.fullmatch("[a-f0-9]{64}", root)
                and version.startswith("bh ") and re.fullmatch("[a-f0-9]{64}", row["binary"])
                and row["executable_bytes"] > 0 and row["built"] > 0 and (row["built"] == 1) == (i > 0)
                and row["wall_ns"]/1e9 >= stages["total"] > 0, "Incorrect build or timing")
        versions.add(version)
        if i:
            samples[row["frontend"]].append(dict(wall=row["wall_ns"]/1e9, **stages))
    require(len(versions) == 1 and len(set(roots.values())) == n+1, "Repeated edit or different version")
    for a, edits in samples.items():
        require(len({r["binary"] for r in rows if r["frontend"] == a}) == n+1, "Reused binary")
        print(a or "default", "median seconds",
              {k: round(statistics.median(e[k] for e in edits), 3) for k in ("wall", *PASSES)})
    return header, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--revision", help="Trusted Git revision with the quick profile")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--edits", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--workers", type=int, default=4, help="Frontend workers in the second arm")
    args = parser.parse_args()
    if args.audit:
        audit(args.audit)
        return
    if not args.out or not 1 <= args.workers <= args.jobs <= 64 or not 1 <= args.edits <= 100:
        parser.error("Use --out, 1–64 jobs, at most that many workers and 1–100 edits")
    collect(args)
    audit(args.out)


if __name__ == "__main__":
    main()

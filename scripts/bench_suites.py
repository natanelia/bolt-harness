#!/usr/bin/env python3
"""Compare Rust integration test layouts with the same prebuilt CLI and crates.

Uses a trusted Bolt revision that still has the individual integration targets.
Build and run in a fresh private copy. No downloads or project code from users.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

from bench_build import build_env, capture, command, record, require, unique_size

SCHEMA = "bolt.test-layout/1"
# Fixed before timing, by area. Deliberately fail on unclassified tests.
FAMILIES = {
    "actions": "agent_cli continuation follow guidance handles learn timing".split(),
    "checks": "acceptance obligations presence recipe recovery regrade removal retention undo verify_export volatile witness".split(),
    "protocols": "bedrock codex doctor mcp policy session".split(),
    "source": "globs impact pool ranges scan workspace".split(),
}
FOCUS = "acceptance"
ARBITER = "cli"


def grouped(source):
    """Convert only the module reference and the relative fixture path."""
    require(source.count(b"mod common;\n") == 1 and source.count(b"use common::*;") == 1,
            "Unexpected helper layout")
    body = source.replace(b"mod common;\n", b"").replace(b"use common::*;", b"use crate::common::*;")
    for macro in (b"include_str!", b"include_bytes!"):
        body = body.replace(macro+b'("fixtures/', macro+b'("../fixtures/')
    return body


def suite_root(names):
    header = ('//! CLI integration tests share a single copy of the process fixtures.\n'
              '#[path = "../common/mod.rs"]\nmod common;\n\n')
    return (header + "".join(f"mod {name};\n" for name in sorted(names))).encode()


def grouping(names, arm):
    if arm == "group":
        return {ARBITER: names}
    require(arm == "families" and sorted(t for items in FAMILIES.values() for t in items) == sorted(names),
            "Unexpected test modules")
    return FAMILIES


def variants(source, revision, arm):
    tests = source/"tests"
    listing = command("git", "ls-tree", "-r", revision, "--", "tests")
    bodies = {}
    for line in listing.splitlines():
        metadata, name = line.split("\t")
        if not re.fullmatch(r"tests/(?:[a-z_0-9]+\.rs|common/mod\.rs|fixtures/codex_cli\.py)", name):
            continue
        mode, kind, oid = metadata.split()
        require(kind == "blob" and mode in ("100644", "100755"), "Unexpected fixture")
        body = subprocess.check_output(["git", "cat-file", "blob", oid], cwd=Path(__file__).resolve().parents[1])
        dst = source/name
        dst.parent.mkdir(parents=True, exist_ok=True)
        with dst.open("xb") as file:
            file.write(body)
        if dst.parent == tests:
            bodies[dst.stem] = body
    require(FOCUS in bodies and ARBITER not in bodies, "Expected an individual test layout")
    groups = grouping(sorted(bodies), arm)
    for key, modules in groups.items():
        group = tests/key
        group.mkdir()
        for name in modules:
            (group/f"{name}.rs").write_bytes(grouped(bodies[name]))
        (group/"main.rs").write_bytes(suite_root(modules))
    return sorted(bodies), groups


def run(argv, env, cwd):
    start = time.perf_counter_ns()
    p = subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=1800)
    elapsed = time.perf_counter_ns()-start
    if p.returncode:
        print(p.stderr.decode(errors="replace")[-600:], p.stdout.decode(errors="replace")[-1000:], flush=True)
        raise ValueError(f"Failed {Path(argv[0]).name}, exit {p.returncode}")
    return elapsed, p.stdout.decode()


def compile_tests(cwd, env, names, jobs):
    test_args = [part for name in names for part in ("--test", name)]
    argv = ["cargo", "test", "--locked", "--offline", "--no-run", "--message-format=json",
            "-j", str(jobs), *test_args]
    ns, lines = run(argv, env, cwd)
    artifacts = [json.loads(line) for line in lines.splitlines()]
    files, compiled = {}, []
    for item in artifacts:
        if item.get("reason") != "compiler-artifact":
            continue
        name = item["target"]["name"]
        if item["target"]["kind"] == ["test"]:
            require(name in names and name not in files, "Unexpected test")
            files[name] = Path(item["executable"])
            if not item["fresh"]:
                compiled.append(name)
        elif item["target"]["kind"] != ["custom-build"]:
            require(item["fresh"], "The CLI or a shared dependency changed")
    require(sorted(files) == sorted(names), "Missing test target")
    return ns, sorted(compiled), files


def verify(cwd, env, files, jobs):
    manifest, outcomes = [], []
    elapsed = 0
    for name, exe in sorted(files.items()):
        prefix = "" if name == ARBITER or name in FAMILIES else name+"::"
        _, text = run([exe, "--list", "--format=terse"], env, cwd)
        manifest.extend(prefix+t.removesuffix(": test") for t in text.splitlines() if t.endswith(": test"))
        ns, text = run([exe, f"--test-threads={jobs}", "--color=never"], env, cwd)
        elapsed += ns
        outcomes.extend(prefix+t for t in re.findall(r"^test ([a-zA-Z0-9_:]+) \.\.\. ok$", text, re.M))
    require(manifest and sorted(manifest) == sorted(outcomes) and len(set(manifest)) == len(manifest),
            "Missing, skipped or duplicate integration results")
    return elapsed, sorted(manifest)


def sequence(n, arm):
    targets = ("individual", arm)
    phases = [("initial", 0), ("unchanged", 0)]
    for i in range(1, n+1):
        phases.extend([("single", i), ("common", i)])
    for pos, (phase, index) in enumerate(phases):
        order = targets if (pos + pos//2) % 2 == 0 else targets[::-1]
        yield phase, index, order


def collect(args):
    revision = command("git", "rev-parse", "--verify", "--end-of-options", args.revision+"^{commit}")
    with tempfile.TemporaryDirectory(dir=args.work, prefix="bolt-tests-") as tmp, args.out.open("x") as f:
        root = Path(tmp).resolve()
        source = capture(revision, root)
        candidate = "families" if args.families else "group"
        names, groups = variants(source, revision, candidate)
        focus, = (key for key, items in groups.items() if FOCUS in items)
        target = root/"target"
        env = build_env("lean", target)
        ns, _ = run(["cargo", "build", "--bin", "bh", "--locked", "--offline",
                     "-j", str(args.jobs)], env, source)
        exe = target/"debug"/("bh.exe" if os.name == "nt" else "bh")
        hold = hashlib.sha256(exe.read_bytes()).hexdigest()
        record(f, dict(schema=SCHEMA, revision=revision, initial_ns=ns, targets=names, count=args.edits,
                       layout=candidate, modules=groups,
                       jobs=args.jobs, binary=hold, cargo=command("cargo", "-V"), rustc=command("rustc", "-vV"),
                       target_bytes=unique_size(target), driver=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
        print("CLI and dependencies", round(ns/1e9, 3), "s", flush=True)
        tests = source/"tests"
        pairs = {"individual": names, candidate: sorted(groups)}
        for phase, index, order in sequence(args.edits, candidate):
            if phase in ("single", "common"):
                affected = [tests/"common/mod.rs"] if phase == "common" else [
                    tests/f"{FOCUS}.rs", tests/focus/f"{FOCUS}.rs"]
                for file in affected:
                    with file.open("a") as out:
                        out.write(f'\nconst _: usize = {index};\n')
            for arm in order:
                ns, compiled, files = compile_tests(source, env, pairs[arm], args.jobs)
                elapsed, manifest = verify(source, env, files, args.jobs)
                size = sum(p.stat().st_size for p in files.values())
                record(f, dict(phase=phase, index=index, arm=arm, compiled=compiled, wall_ns=ns,
                               execution_ns=elapsed, total_binary_bytes=size, passed=manifest))
                os.fsync(f.fileno())
                print(arm, phase, index, len(compiled), "compiled", round(ns/1e9, 3), "s",
                      len(manifest), "passed", flush=True)
        require(hold == hashlib.sha256(exe.read_bytes()).hexdigest(), "CLI changed")
        record(f, dict(binary=hold, complete=True))


def audit(path):
    h, *rows, end = map(json.loads, path.read_text().splitlines())
    require(h["schema"] == SCHEMA and end == dict(binary=h["binary"], complete=True)
            and 1 <= h["count"] <= 100 and h["initial_ns"] > 0 and h["jobs"] > 0
            and re.fullmatch("[0-9a-f]{40}", h["revision"])
            and all(re.fullmatch("[0-9a-f]{64}", h[k]) for k in ("binary", "driver")),
            "Unconfirmed build")
    names = h["targets"]
    candidate = h.get("layout", "group")
    groups = grouping(names, candidate)
    require(("layout" not in h and "modules" not in h) or h.get("modules") == groups, "Different test modules")
    focus, = (key for key, items in groups.items() if FOCUS in items)
    require(names == sorted(set(names)) and FOCUS in names and ARBITER not in names
            and [(r["phase"], r["index"], r["arm"]) for r in rows] ==
            [(p, i, arm) for p, i, order in sequence(h["count"], candidate) for arm in order], "Missing build")
    tests = rows[0]["passed"]
    require(tests and tests == sorted(set(tests)) and sorted({t.split("::")[0] for t in tests}) == names,
            "No complete inventory")
    for r in rows:
        individual = r["arm"] == "individual"
        expected = names if individual else sorted(groups)
        if r["phase"] == "single":
            expected = [FOCUS] if individual else [focus]
        if r["phase"] == "unchanged":
            expected = []
        require(r["compiled"] == expected and r["passed"] == tests and
                all(r[k] > 0 for k in ("wall_ns", "execution_ns", "total_binary_bytes")),
                "Changed build or test inventory")
    for phase in ("initial", "unchanged", "single", "common"):
        print(phase, "median s", *(round(statistics.median(
            r["wall_ns"] for r in rows if r["phase"] == phase and r["arm"] == arm)/1e9, 3)
                                  for arm in ("individual", candidate)))
    return h, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--revision")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--edits", type=int, default=1)
    parser.add_argument("--families", action="store_true", help="Compare the original targets with four suites")
    args = parser.parse_args()
    if args.audit:
        audit(args.audit)
        return
    if not args.out or not (1 <= args.edits <= 100 and 1 <= args.jobs <= 64):
        parser.error("Supply --out, 1–100 edits and 1–64 jobs")
    collect(args)
    audit(args.out)


if __name__ == "__main__":
    main()

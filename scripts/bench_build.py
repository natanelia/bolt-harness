#!/usr/bin/env python3
"""Measure a source edit and one verified test in isolated, offline Cargo builds.

The initial target directories are empty. Registry contents may be warm.
The selected revision must be trusted to run its Cargo scripts and tests.
Only temporary snapshots are edited. The live checkout is never cleaned.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile
import time

from build_matrix import capture
from package import command, require, source_fingerprint
from search_fixtures import record

SCHEMA = "bolt.build-loop/1"
LEAF = "src/problem.rs"
TITLE = "Incomplete evidence"
TEST = "problem::bolt_edit_probe"
PROBE = b'''
#[test]
fn bolt_edit_probe() {
    assert_eq!(Status::Partial.title(), std::env::var("BH_PROBE_TITLE").unwrap());
    assert_eq!(env!("BOLT_CHECKER_SOURCES"), std::env::var("BH_PROBE_SOURCES").unwrap());
}
'''
# Overlay only the settings being tested. Inherit Cargo's ordinary defaults
# in the stock arm, including incremental compilation of local crates.
LEAN = dict(CARGO_PROFILE_DEV_DEBUG="0", CARGO_PROFILE_TEST_DEBUG="0")
ARMS = {
    "session": dict(**LEAN, CARGO_INCREMENTAL="0"),
    "lean": dict(**LEAN, CARGO_INCREMENTAL="1"),
    "stock": {},
    "llvm": dict(**LEAN, CARGO_INCREMENTAL="1"),
    "cranelift": dict(**LEAN, CARGO_INCREMENTAL="1"),
    "lines": dict(CARGO_PROFILE_DEV_DEBUG="line-tables-only", CARGO_PROFILE_TEST_DEBUG="line-tables-only"),
}


def unique_size(target):
    seen = set()
    total = 0
    for folder, _, files in os.walk(target):
        for name in files:
            stat = (Path(folder)/name).stat()
            key = stat.st_dev, stat.st_ino
            if key not in seen:
                seen.add(key)
                total += stat.st_size
    return total


def build_env(arm, target):
    env = {k: v for k, v in os.environ.items() if k in
           ("PATH", "HOME", "RUSTUP_HOME", "RUSTUP_TOOLCHAIN", "CARGO_HOME", "TMPDIR", "LANG", "CC", "CXX", "AR",
            "SystemRoot", "SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "LIB", "INCLUDE", "SDKROOT")}
    env.update(CARGO_TARGET_DIR=str(target), CARGO_TERM_COLOR="never", RUSTUP_AUTO_INSTALL="0", **ARMS[arm])
    return env


def contents(source):
    return {p.relative_to(source).as_posix(): p.read_bytes()
            for p in source.rglob("*") if p.is_file()}


def compiler_args(arm):
    if arm in ("llvm", "cranelift"):
        return ["-Zcodegen-backend", "--config", f'profile.test.package.bolt-harness.codegen-backend="{arm}"', "-v"]
    return []


def confirm_backend(log, arm, phase):
    if not compiler_args(arm):
        return
    selected = [line for line in log.splitlines() if "Running " in line and "--crate-name bh " in line]
    if phase == "unchanged":
        require(not selected, "Unexpected compilation")
        return
    require(len(selected) == 1 and re.search(rf"-Z ?codegen-backend={arm}(?: |`|$)", selected[0]),
            "Could not verify the requested compiler backend")


def measure(source, target, env, jobs, title, fingerprint, phase, arm, index):
    argv = ["cargo", *compiler_args(arm), "test", "--offline", "--locked", "--bin", "bh",
            "-j", str(jobs), "--timings", "--message-format=json", "--", "--exact", TEST]
    run = dict(env, BH_PROBE_TITLE=title, BH_PROBE_SOURCES=fingerprint)
    start = time.perf_counter_ns()
    proc = subprocess.run(argv, cwd=source, env=run, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=1800)
    elapsed = time.perf_counter_ns() - start
    lines = proc.stdout.decode().splitlines()
    messages = [json.loads(line) for line in lines if line.startswith("{")]
    if proc.returncode:
        for item in messages:
            if item["reason"] == "compiler-message":
                print(item["message"]["rendered"][:900], flush=True)
        print(proc.stderr.decode(errors="replace")[-900:], "\n".join(lines[-8:])[-900:], flush=True)
        raise ValueError("Cargo or the edit probe failed")
    confirm_backend(proc.stderr.decode(errors="replace"), arm, phase)
    require(f"test {TEST} ... ok" in lines and any(x.startswith("test result: ok. 1 passed;") for x in lines),
            "Cargo did not run the intended probe")
    artifacts = [m for m in messages if m["reason"] == "compiler-artifact"]
    exe, = (m for m in artifacts if m["target"]["name"] == "bh" and m.get("executable"))
    compiled = [m for m in artifacts if not m["fresh"]]
    deps = [m for m in compiled if not m["package_id"].startswith("path+")]
    require(exe["fresh"] == (phase == "unchanged") and (phase == "initial" or not deps),
            "Unexpected cache miss or stale binary")
    backend = dict(backend=arm) if compiler_args(arm) and phase != "unchanged" else {}
    return dict(arm=arm, phase=phase, index=index, fingerprint=fingerprint, wall_ns=elapsed, **backend,
                executable_bytes=Path(exe["executable"]).stat().st_size, target_bytes=unique_size(target),
                debug=exe["profile"].get("debuginfo"), debug_assertions=exe["profile"]["debug_assertions"],
                opt=exe["profile"]["opt_level"], compiled=len(compiled), dependencies=len(deps),
                fresh=exe["fresh"], test=TEST, verified=True)


def sequence(arms, count):
    for pos, phase in enumerate(["initial", "unchanged"]+["edit"]*count):
        # Reverse arm order in adjacent rounds. Edits never reuse old bytes.
        for arm in (arms if pos % 2 == 0 else arms[::-1]):
            yield phase, max(pos-1, 0), arm


def title_for(index):
    return f"{TITLE} {index:04d}"


def collect(args):
    revision = command("git", "rev-parse", "--verify", "--end-of-options", args.revision+"^{commit}")
    if any(compiler_args(a) for a in args.arms):
        require("-nightly" in command("rustc", "-V"), "The backend comparison requires nightly Rust")
    with tempfile.TemporaryDirectory(dir=args.work, prefix="bolt-build-") as tmp, args.out.open("x") as f:
        root = Path(tmp).resolve()
        source = capture(revision, root)
        data = contents(source)
        leaf = source/LEAF
        template = data[LEAF]
        require(template.count(TITLE.encode()) == 1, "Changed title fixture")
        leaf.chmod(0o600)
        targets = {arm: root/("target-"+arm) for arm in args.arms}
        drive = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        header = dict(schema=SCHEMA, revision=revision, source=source_fingerprint(data), driver=drive,
                      arms=args.arms, overrides={a: ARMS[a] for a in args.arms}, count=args.edits, jobs=args.jobs,
                      cargo=command("cargo", "-V"), rustc=command("rustc", "-vV"),
                      host=platform.system(), arch=platform.machine(), started_ns=time.time_ns())
        record(f, header)
        print("Start", revision, *args.arms, flush=True)
        last = None
        for phase, index, arm in sequence(args.arms, args.edits):
            title = title_for(index)
            if last != index:
                body = template.replace(TITLE.encode(), title.encode())+PROBE
                leaf.write_bytes(body)
                data[LEAF] = body
                last = index
            target = targets[arm]
            row = measure(source, target, build_env(arm, target), args.jobs, title, source_fingerprint(data),
                          phase, arm, index)
            record(f, row)
            os.fsync(f.fileno())
            print(arm, phase, index, round(row["wall_ns"]/1e9, 3), "s", row["dependencies"], "dependencies",
                  round(row["target_bytes"]/1048576, 1), "MiB", flush=True)
        require(contents(source) == data, "Build changed the source")
        record(f, dict(finished_ns=time.time_ns()))


def audit(path):
    h, *data, footer = map(json.loads, path.read_text().splitlines())
    arms, n = h["arms"], h["count"]
    require(h["schema"] == SCHEMA and 0 < h["started_ns"] < footer["finished_ns"] and 1 <= n <= 100
            and 1 <= h["jobs"] <= 64 and len(set(arms)) == len(arms) and arms
            and all(a in ARMS for a in arms) and h["overrides"] == {a: ARMS[a] for a in arms}
            and re.fullmatch(r"[0-9a-f]{40}", h["revision"])
            and all(re.fullmatch(r"[0-9a-f]{64}", h[k]) for k in ("source", "driver")), "Unknown build settings")
    require([(r["phase"], r["index"], r["arm"]) for r in data] == list(sequence(arms, n)),
            "Missing or reordered edit")
    seen = {}
    for row in data:
        phase, index = row["phase"], row["index"]
        root = row["fingerprint"]
        arm = row["arm"]
        backend = arm if compiler_args(arm) and phase != "unchanged" else None
        require(row.get("backend") == backend and (not backend or "-nightly" in h["rustc"])
                and row["debug"] == {"stock": 2, "lines": "line-tables-only"}.get(arm, 0),
                "Unconfirmed backend or debug settings")
        require(re.fullmatch(r"[0-9a-f]{64}", root) and root != h["source"] and seen.setdefault(index, root) == root
                and row["fresh"] is (phase == "unchanged") and (row["dependencies"] > 0) == (phase == "initial")
                and (row["compiled"] == 0) == (phase == "unchanged") and row["compiled"] >= row["dependencies"] >= 0
                and row["test"] == TEST and row["verified"] is True and row["debug_assertions"] is True
                and row["opt"] == "0" and row["wall_ns"] > 0 and row["target_bytes"] >= row["executable_bytes"] > 0,
                "Mismatched source, cache or test")
    require(len(set(seen.values())) == n+1, "Reused edit")
    for arm in arms:
        initial, fresh, *edits = [r for r in data if r["arm"] == arm]
        print(arm, "initial / unchanged / median edit",
              *(round(t/1e9, 3) for t in (initial["wall_ns"], fresh["wall_ns"],
                                          statistics.median(r["wall_ns"] for r in edits))),
              "s, peak target", round(max(r["target_bytes"] for r in edits)/1048576, 1), "MiB")
    return h, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--revision", help="Trusted local Git revision to compile")
    parser.add_argument("--arms", choices=tuple(ARMS), nargs="+", default=["lean", "session", "stock", "lines"],
                        help="llvm and cranelift require the same nightly toolchain with the Cranelift component")
    parser.add_argument("--edits", type=int, default=5)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--work", type=Path, help="Existing parent directory for isolated temporary builds")
    parser.add_argument("--out", type=Path, help="New output path outside the temporary builds")
    args = parser.parse_args()
    if args.audit:
        audit(args.audit)
        return
    if not args.out or len(set(args.arms)) != len(args.arms) or not (1 <= args.edits <= 100 and 1 <= args.jobs <= 64):
        parser.error("Provide --out, unique build arms, 1–100 edits and 1–64 build jobs")
    collect(args)
    audit(args.out)


if __name__ == "__main__":
    main()

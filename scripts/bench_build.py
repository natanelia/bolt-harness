#!/usr/bin/env python3
"""Measure an edit with Cargo check, build or a verified unit test, offline.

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
from package import check_binary_source, command, require, source_fingerprint
from search_fixtures import record

SCHEMA = "bolt.build-loop/2"
MODES = ("test", "unit", "check", "build")
CORE = "crates/bolt-core/src/problem.rs"
LEAF = "src/problem.rs"
CONTROLLER = "src/agent.rs"
DIAGNOSTIC = "Provide one task up to 4096 bytes."
TITLE = "Incomplete evidence"
TEST = "problem::bolt_edit_probe"
PROBE_START = b'''
#[test]
fn bolt_edit_probe() {
    assert_eq!(Status::Partial.title(), std::env::var("BH_PROBE_TITLE").unwrap());
'''
UNIT_PROBE = PROBE_START + b"}\n"
PROBE = PROBE_START + b'''    assert_eq!(env!("BOLT_CHECKER_SOURCES"), std::env::var("BH_PROBE_SOURCES").unwrap());
}
'''
# Overlay only the settings being tested. Inherit Cargo's ordinary defaults
# in the stock arm, including incremental compilation of local crates.
LEAN = dict(CARGO_PROFILE_DEV_DEBUG="0", CARGO_PROFILE_TEST_DEBUG="0")
ARMS = {
    "session": dict(**LEAN, CARGO_INCREMENTAL="0"),
    "lean": dict(**LEAN, CARGO_INCREMENTAL="1"),
    "stock": {},
    "quick": {},
    "release": {},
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


def validate_action(action, arms):
    require(action in MODES
            and ("release" not in arms or action == "build")
            and (action == "test" or not any(compiler_args(a) for a in arms)),
            "Release is measured with build. Backend trials need the test action.")


def selectors(action, leaf):
    """A unit probe only needs the target that owns the edited function."""
    if leaf == CONTROLLER:
        require(action in ("build", "check"), "Use build or check for a controller-only edit")
        return "bh", None
    require(leaf in (LEAF, CORE), "Unknown location for the status text")
    if action == "unit":
        return ("bolt_core" if leaf == CORE else "bh"), TEST
    if action == "test":
        return "bh", (TEST if leaf == LEAF else "bolt_edit_probe")
    return "bh", None


def check_result(action, source, env, title, fingerprint, lines, messages, exe, test=TEST):
    expected = [[key, val] for msg in messages if msg["reason"] == "build-script-executed"
                for key, val in msg["env"] if key == "BOLT_CHECKER_SOURCES"]
    if exe.get("target", {}).get("name") == "bolt_core":
        require(action == "unit" and not expected, "Expected an isolated library test")
    else:
        require(expected == [["BOLT_CHECKER_SOURCES", fingerprint]], "Unexpected checker build input")
    require(messages[-1] == {"reason": "build-finished", "success": True}, "Incomplete Cargo result")
    if action == "check":
        require(exe["executable"] is None and not exe["profile"]["test"], "Expected a type check")
        return dict(executable_bytes=0, test=None)
    path = Path(exe["executable"])
    if action in ("test", "unit"):
        require(exe["profile"]["test"] and f"test {test} ... ok" in lines
                and any(x.startswith("test result: ok. 1 passed;") for x in lines),
                "Cargo did not run the intended probe")
        return dict(executable_bytes=path.stat().st_size, test=test)
    data = path.read_bytes()
    check_binary_source(data, fingerprint)
    require(not exe["profile"]["test"] and title.encode() in data, "Missing status text in the application")
    version = subprocess.check_output([path, "--version"], cwd=source, env=env, timeout=10).decode().strip()
    require(version == "bh "+exe["package_id"].rsplit("#", 1)[-1].rsplit("@", 1)[-1], "Unexpected application version")
    return dict(executable_bytes=len(data), test=None, version=version, binary=hashlib.sha256(data).hexdigest())


def measure(source, target, env, jobs, title, fingerprint, phase, arm, index, action, leaf):
    program, test = selectors(action, leaf)
    kind = "lib" if program == "bolt_core" else "bin"
    select = ["-p", "bolt-core", "--lib"] if kind == "lib" else ["--bin", "bh"]
    verb = "test" if test else action
    profile = ["--profile", arm] if arm in ("quick", "release") else []
    argv = ["cargo", *compiler_args(arm), verb, *profile, "--offline", "--locked", *select,
            "-j", str(jobs), "--timings", "--message-format=json"]
    run = env
    if test:
        argv.extend(["--", "--exact", test])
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
    artifacts = [m for m in messages if m["reason"] == "compiler-artifact"]
    exe, = (m for m in artifacts if m["target"]["name"] == program and m["target"]["kind"] == [kind])
    result = check_result(action, source, env, title, fingerprint, lines, messages, exe, test)
    compiled = [m for m in artifacts if not m["fresh"]]
    deps = [m for m in compiled if not m["package_id"].startswith("path+")]
    require(exe["fresh"] == (phase == "unchanged") and (phase == "initial" or not deps),
            "Unexpected cache miss or stale binary")
    backend = dict(backend=arm) if compiler_args(arm) and phase != "unchanged" else {}
    return dict(arm=arm, phase=phase, index=index, fingerprint=fingerprint, wall_ns=elapsed, **backend,
                **result, target_bytes=unique_size(target),
                debug=exe["profile"].get("debuginfo"), debug_assertions=exe["profile"]["debug_assertions"],
                opt=exe["profile"]["opt_level"], overflow=exe["profile"]["overflow_checks"],
                compiled=len(compiled), dependencies=len(deps),
                fresh=exe["fresh"], verified=True)


def sequence(arms, count):
    for pos, phase in enumerate(["initial", "unchanged"]+["edit"]*count):
        # Reverse arm order in adjacent rounds. Edits never reuse old bytes.
        for arm in (arms if pos % 2 == 0 else arms[::-1]):
            yield phase, max(pos-1, 0), arm


def title_for(index, original=TITLE):
    return f"{original} {index:04d}"


def keep_product(target, arm, row, destination):
    """Retain only the unmodified, verified executable for runtime comparisons."""
    folder = arm if arm in ("quick", "release") else "debug"
    binary = target/folder/("bh.exe" if os.name == "nt" else "bh")
    data = binary.read_bytes()
    require(row["phase"] == "initial" and row["test"] is None and
            hashlib.sha256(data).hexdigest() == row["binary"] and row["executable_bytes"] == len(data),
            "Refusing a changed application or a test executable")
    with destination.open("xb") as output:
        require(output.write(data) == len(data), "Short copy")
    destination.chmod(0o500)


def collect(args):
    revision = command("git", "rev-parse", "--verify", "--end-of-options", args.revision+"^{commit}")
    validate_action(args.action, args.arms)
    if "quick" in args.arms:
        manifest = command("git", "show", revision+":Cargo.toml")
        require("[profile.quick]" in manifest, "Choose a revision with the quick profile")
    if any(compiler_args(a) for a in args.arms):
        require("-nightly" in command("rustc", "-V"), "The backend comparison requires nightly Rust")
    with tempfile.TemporaryDirectory(dir=args.work, prefix="bolt-build-") as tmp, args.out.open("x") as f:
        root = Path(tmp).resolve()
        source = capture(revision, root)
        data = contents(source)
        if args.controller_edit:
            relative, original = CONTROLLER, DIAGNOSTIC
        else:
            relative, = (k for k in (LEAF, CORE) if k in data)
            original = TITLE
        _, test = selectors(args.action, relative)
        leaf = source/relative
        template = data[relative]
        require(template.count(original.encode()) == 1, "Changed edit fixture")
        leaf.chmod(0o600)
        targets = {arm: root/("target-"+arm) for arm in args.arms}
        drive = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        header = dict(schema=SCHEMA, action=args.action, leaf=relative, revision=revision, source=source_fingerprint(data), driver=drive,
                      arms=args.arms, overrides={a: ARMS[a] for a in args.arms}, count=args.edits, jobs=args.jobs,
                      cargo=command("cargo", "-V"), rustc=command("rustc", "-vV"),
                      host=platform.system(), arch=platform.machine(), started_ns=time.time_ns())
        record(f, header)
        print("Start", revision, *args.arms, flush=True)
        if test == "bolt_edit_probe":
            # The controller owns the whole-checker identity even when
            # the edited value comes from another local package.
            main = source/"src/main.rs"
            main.chmod(0o600)
            data["src/main.rs"] += PROBE
            main.write_bytes(data["src/main.rs"])
        elif test == TEST:
            # Library-only tests cannot establish a controller fingerprint.
            template += PROBE if args.action == "test" else UNIT_PROBE
        last = None
        for phase, index, arm in sequence(args.arms, args.edits):
            title = title_for(index, original) if index or test else original
            if last != index and (index or test):
                body = template.replace(original.encode(), title.encode())
                leaf.write_bytes(body)
                data[relative] = body
                last = index
            target = targets[arm]
            row = measure(source, target, build_env(arm, target), args.jobs, title, source_fingerprint(data),
                          phase, arm, index, args.action, relative)
            if args.keep_binary and phase == "initial":
                keep_product(target, arm, row, args.keep_binary)
            record(f, row)
            os.fsync(f.fileno())
            print(arm, phase, index, round(row["wall_ns"]/1e9, 3), "s", row["dependencies"], "dependencies",
                  round(row["target_bytes"]/1048576, 1), "MiB", flush=True)
        require(contents(source) == data, "Build changed the source")
        record(f, dict(finished_ns=time.time_ns()))


def audit(path):
    h, *data, footer = map(json.loads, path.read_text().splitlines())
    arms, n = h["arms"], h["count"]
    action = h.get("action")
    if h["schema"] == "bolt.build-loop/1" and "action" not in h:
        action = "test"
    else:
        require(h["schema"] == SCHEMA, "Unknown build trial")
    validate_action(action, arms)
    _, test = selectors(action, h.get("leaf", LEAF))
    require(0 < h["started_ns"] < footer["finished_ns"] and 1 <= n <= 100
            and 1 <= h["jobs"] <= 64 and len(set(arms)) == len(arms) and arms
            and all(a in ARMS for a in arms) and h["overrides"] == {a: ARMS[a] for a in arms}
            and re.fullmatch(r"[0-9a-f]{40}", h["revision"])
            and all(re.fullmatch(r"[0-9a-f]{64}", h[k]) for k in ("source", "driver")), "Unknown build settings")
    require([(r["phase"], r["index"], r["arm"]) for r in data] == list(sequence(arms, n)),
            "Missing or reordered edit")
    seen, products, versions = {}, {}, set()
    for row in data:
        phase, index = row["phase"], row["index"]
        root = row["fingerprint"]
        arm = row["arm"]
        backend = arm if compiler_args(arm) and phase != "unchanged" else None
        require(row.get("backend") == backend and (not backend or "-nightly" in h["rustc"])
                and row["debug"] == {"stock": 2, "lines": "line-tables-only", "quick": "line-tables-only"}.get(arm, 0),
                "Unconfirmed backend or debug settings")
        base = test is None and index == 0
        if action == "build":
            sha = row["binary"]
            require(re.fullmatch(r"[0-9a-f]{64}", sha) and products.setdefault((arm, index), sha) == sha
                    and row["version"].startswith("bh "), "Changed build product")
            versions.add(row["version"])
        require(re.fullmatch(r"[0-9a-f]{64}", root) and (root == h["source"]) == base
                and seen.setdefault(index, root) == root
                and row["fresh"] is (phase == "unchanged") and (row["dependencies"] > 0) == (phase == "initial")
                and (row["compiled"] == 0) == (phase == "unchanged") and row["compiled"] >= row["dependencies"] >= 0
                and row["test"] == test and row["verified"] is True
                and (h["schema"] != SCHEMA or row["overflow"] is (arm != "release"))
                and row["debug_assertions"] is (arm != "release") and row["opt"] == ("3" if arm == "release" else "0")
                and row["wall_ns"] > 0 and row["target_bytes"] >= row["executable_bytes"] >= 0
                and (row["executable_bytes"] == 0) == (action == "check"), "Mismatched source, cache or test")
    if action == "build":
        require(len(versions) == 1 and all(len({products[a, i] for i in range(n+1)}) == n+1 for a in arms),
                "Reused binary or changed version")
    require(len(set(seen.values())) == n+1, "Reused edit")
    for arm in arms:
        initial, fresh, *edits = [r for r in data if r["arm"] == arm]
        print(arm, "initial / unchanged / median edit",
              *(round(t/1e9, 3) for t in (initial["wall_ns"], fresh["wall_ns"],
                                          statistics.median(r["wall_ns"] for r in edits))),
              "s, largest sampled target", round(max(r["target_bytes"] for r in [initial, fresh, *edits])/1048576, 1),
              "MiB")
    return h, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--revision", help="Trusted local Git revision to compile")
    parser.add_argument("--controller-edit", action="store_true",
                        help="Change a diagnostic in the agent loop for a build or check trial.")
    parser.add_argument("--action", choices=MODES, default="test",
                        help="test compiles the controller probe. unit selects only the package owning the edit.")
    parser.add_argument("--arms", choices=tuple(ARMS), nargs="+", default=["stock"],
                        help="llvm and cranelift require the same nightly toolchain with the Cranelift component")
    parser.add_argument("--edits", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--keep-binary", type=Path,
                        help="Copy the initial application to a new path. Requires one build arm.")
    parser.add_argument("--work", type=Path, help="Existing parent directory for isolated temporary builds")
    parser.add_argument("--out", type=Path, help="New output path outside the temporary builds")
    args = parser.parse_args()
    if args.audit:
        audit(args.audit)
        return
    if not args.out or len(set(args.arms)) != len(args.arms) or not (1 <= args.edits <= 100 and 1 <= args.jobs <= 64):
        parser.error("Provide --out, unique build arms, 1–100 edits and 1–64 build jobs")
    if args.controller_edit and args.action not in ("build", "check"):
        parser.error("Use --controller-edit with --action build or --action check")
    if args.keep_binary and (args.action != "build" or len(args.arms) != 1 or
                             args.keep_binary.exists() or args.keep_binary.is_symlink()):
        parser.error("Use --keep-binary with one build arm and a fresh output name")
    collect(args)
    audit(args.out)


if __name__ == "__main__":
    main()

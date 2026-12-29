#!/usr/bin/env python3
"""Run the same Rust black-box CLI tests on two native builds.

No changed assertions, shell wrappers, provider accounts or live services.
Each test gets a new process group, private HOME, empty stdin and an
independent 30 s wall timeout. Only test names and outcomes are retained.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import time
import tomllib

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ("actions", "checks", "protocols", "source")
ARMS = ("rust", "clever")
LIBS = ("crc32fast", "hex", "libc", "serde_json", "sha2", "tempfile")
MANIFEST = """[workspace]
resolver = "3"
[package]
name = "nymcode-cli-oracles"
version = "0.1.0"
edition = "2024"
publish = false
[lib]
path = "blank.rs"
[dependencies]
crc32fast = "1"
hex = "0.4"
libc = "0.2"
serde_json = "1"
sha2 = "0.10"
tempfile = "3"
"""
SCHEMA = "bolt.port-workflows/1"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory():
    files = sorted(p for p in (ROOT/"tests").rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return {str(p.relative_to(ROOT)): digest(p) for p in [ROOT/"Cargo.lock", *files]}


def packages(lock):
    return {(p["name"], p["version"], p.get("source"), p.get("checksum"))
            for p in tomllib.loads(lock.read_text())["package"] if "source" in p}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compile_tests(work, jobs):
    """No builds of either product, just the test framework and its dependencies."""
    (work/"Cargo.toml").write_text(MANIFEST)
    (work/"blank.rs").write_text("".join(f"use {lib} as _;\n" for lib in LIBS))
    shutil.copyfile(ROOT/"Cargo.lock", work/"Cargo.lock")
    env = dict(os.environ, CARGO_TARGET_DIR=str(work/"artifacts"),
               CARGO_PROFILE_DEV_DEBUG="0", CARGO_INCREMENTAL="0",
               CARGO_BIN_EXE_nymcode=str(work/"nymcode"))
    cmd = ["cargo", "build", "--offline", "-j", str(jobs), "--message-format=json"]
    p = subprocess.run(cmd, cwd=work, env=env, check=True, stdout=subprocess.PIPE,
                       timeout=360, text=True)
    require(packages(work/"Cargo.lock") <= packages(ROOT/"Cargo.lock"), "test dependencies changed")
    libs = {r["target"]["name"]: Path(f) for r in map(json.loads, p.stdout.splitlines())
            if r.get("reason") == "compiler-artifact" for f in r["filenames"] if f.endswith(".rlib")}
    flags = ["-Ldependency="+str(p) for p in sorted({f.parent for f in libs.values()})]
    flags.extend(f"--extern={lib}={libs[lib]}" for lib in LIBS)

    def build(group):
        binary = work/group
        path = ROOT/"tests"/group/"main.rs"
        subprocess.run(["rustc", "--test", "--edition=2024", "--crate-name", group,
                        path, "-o", binary, *flags], cwd=work, env=env, check=True, timeout=180)
        listing = subprocess.check_output([binary, "--list"], cwd=work, timeout=10, text=True)
        names = [s.removesuffix(": test") for s in listing.splitlines() if s.endswith(": test")]
        require(names and len(names) == len(set(names)), "missing or duplicate test names")
        return [group+"."+name for name in names]

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return sorted(name for row in pool.map(build, GROUPS) for name in row)


def run_one(work, name):
    group, case = name.split(".", 1)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        env = {"HOME": tmp, "TMPDIR": tmp, "PATH": "/usr/local/bin:/usr/bin:/bin",
               "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
        start = time.monotonic_ns()
        with tempfile.TemporaryFile(dir=tmp) as stream:
            with subprocess.Popen([work/group, "--exact", case, "--nocapture", "--test-threads=1"],
                                  cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                                  stderr=subprocess.STDOUT, start_new_session=True) as p:
                try:
                    code = p.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    p.wait()
                    code = 124
            elapsed = time.monotonic_ns()-start
            stream.seek(0)
            log = stream.read(131072).decode("utf-8", "replace")
        # A filtered, ignored or silently absent test never counts as a pass.
        success = "test result: ok. 1 passed; 0 failed; 0 ignored;"
        if code == 0 and success not in log:
            code = 99
        site = re.search(r"panicked at [^\n]*?([A-Za-z_0-9]+\.rs:\d+):", log)
        return {"exit": code, "elapsed_ns": elapsed,
                "failure_site": site[1] if code and site else None}


def run_all(work, jobs, names, executable):
    # Both runs bind to exactly the same executable path and test code.
    subject = work/"nymcode"
    staged = work/"candidate"
    shutil.copyfile(executable, staged)
    staged.chmod(0o700)
    expected = digest(executable)
    require(expected == digest(staged), "binary changed during staging")
    os.replace(staged, subject)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = dict(zip(names, pool.map(lambda name: run_one(work, name), names), strict=True))
    require(expected == digest(subject) == digest(executable), "test executable changed")
    return expected, rows


def score(data):
    require(data["schema"] == SCHEMA, "unknown schema")
    names = data["cases"]
    require(names and sorted(set(names)) == names and
            {key.split(".", 1)[0] for key in names} == set(GROUPS), "bad test list")
    require(set(data["arms"]) == set(ARMS), "both builds required")
    totals = {}
    for arm, row in data["arms"].items():
        require(re.fullmatch("[a-f0-9]{64}", row["sha256"]) and
                re.fullmatch("[a-f0-9]{40}", row["revision"]), "missing binary or revision")
        require(sorted(row["results"]) == names, "unequal or missing test coverage")
        for item in row["results"].values():
            require(type(item["exit"]) is int and type(item["elapsed_ns"]) is int
                    and item["elapsed_ns"] > 0, "invalid result")
            require(item["exit"] or item["failure_site"] is None, "ambiguous verdict")
        totals[arm] = sum(x["exit"] == 0 for x in row["results"].values())
    return totals


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--audit", type=Path)
    ap.add_argument("--jobs", type=int, choices=range(1, 5), default=3)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--out", type=Path)
    for name in ARMS:
        ap.add_argument("--"+name, type=Path)
        ap.add_argument("--"+name+"-revision")
    args = ap.parse_args()
    if args.audit:
        data = json.loads(args.audit.read_bytes())
    else:
        if not args.out or args.out.exists():
            ap.error("provide a fresh --out")
        for name in ARMS:
            if not getattr(args, name) or not re.fullmatch(
                    "[a-f0-9]{40}", getattr(args, name+"_revision") or ""):
                ap.error(f"--{name} and its full revision are required")
        data = {"schema": SCHEMA, "platform": platform.platform(), "machine": platform.machine(),
                "rustc": subprocess.check_output(["rustc","--version"], text=True).strip(),
                "jobs": args.jobs, "timeout_s": 30, "inputs": inventory(), "arms": {}}
        with tempfile.TemporaryDirectory(dir=args.work, prefix="nymcode-oracles.") as d:
            work = Path(d).resolve()
            data["cases"] = compile_tests(work, args.jobs)
            for arm in ARMS:
                sha, rows = run_all(work, args.jobs, data["cases"], getattr(args, arm))
                data["arms"][arm] = dict(sha256=sha, revision=getattr(args, arm+"_revision"),
                                          results=rows)
        require(data["inputs"] == inventory(), "test inputs changed")
        score(data)
        with args.out.open("x") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
    counts = score(data)
    for name in ARMS:
        print(f"{name}: {counts[name]}/{len(data['cases'])} passed")
    # Preserve the evidence on failure. Missing oracle passes invalidate comparison.
    if counts["rust"] != len(data["cases"]):
        raise SystemExit("reference control failed")
    if counts["clever"] != len(data["cases"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

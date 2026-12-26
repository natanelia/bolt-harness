#!/usr/bin/env python3
"""Measure complete Bolt searches, direct rg and optional Codex read-only rg. Linux, generated data."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import signal
import subprocess
import tempfile
from time import monotonic_ns as clock

from compare import distribution, environment, require
from search_codex import Files
from search_fixtures import clean_env, record
from search_sessions import close, stop, timeout

SEED = 62457
QUERIES = tuple(f"answer_cost_{i:02}" for i in range(8))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


FILTER = "focus_*"


def build(project, count, width, filtered=False, flat=False):
    # Seven unique locations. In the narrowed workload the eighth literal
    # occurs only outside the selection. Counting it invalidates the run.
    selected = [i for i in range(count) if not filtered or i % 64 < 2]
    require(len(selected) >= 7, "Not enough selected files")
    targets = {selected[n * (len(selected) - 1) // 6]: word for n, word in enumerate(QUERIES[:-1])}
    expected = []
    for n in range(count):
        python = n % 2 == 0
        stem = "focus" if filtered and n % 64 < 2 else "source"
        name = f"{stem}_{n:06}." + ("py" if python else "ts")
        if not flat:
            name = f"pkg{n // 64:03}/{name}"
        path = project / name
        if not flat:
            path.parent.mkdir(mode=0o700, exist_ok=True)
        marker = QUERIES[-1] if filtered and n == 2 else targets.get(n, f"price_row_{n:06}")
        start = "" if python else "export const "
        prefix = f"{start}model_id = {n}\n{start}"
        line = f"{prefix}{marker} = model_id + 7\n"
        if n in targets:
            expected.append((marker, name, 2, len(prefix)))
        fill = ("# " if python else "// ") + "quoted value pending\n"
        body = line + (fill * (1 + width // len(fill)))[:width-len(line)]
        require(len(body) == width and body.isascii(), "Bad fixture size")
        path.write_bytes(body.encode())
    return sorted(expected)


def fingerprint(project):
    h = hashlib.sha256()
    for path in sorted(project.rglob("*")):
        stat = path.lstat()
        h.update(path.relative_to(project).as_posix().encode() + b"\0")
        h.update(str((stat.st_mode, stat.st_size, stat.st_ino)).encode() + b"\0")
        if path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()


def rg_args(rg, threads, filtered=False):
    filters = ["--glob", FILTER] if filtered else []
    return [str(rg), *filters, "--no-config", "--no-ignore", "--hidden", "-nHFbo", "--color", "never",
            "--no-heading", "-j", str(threads), *[a for q in QUERIES for a in ("-e", q)], "--", "."]


def native(exe, args, project, env):
    start = clock()
    p = subprocess.run([exe, *args], env=env, cwd=project, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=14)
    elapsed = clock() - start
    require(p.returncode == 0 and not p.stderr, f"Unexpected command outcome {p.returncode}")
    return p.stdout.decode(), elapsed


def read_rg(stdout):
    rows = []
    for raw in stdout.splitlines():
        path, line, offset, query = raw.removeprefix("./").split(":")
        rows.append((query, path, int(line), int(offset)))
    return sorted(rows)


def bolt(binary, project, env, count, width, state, workers=1, launcher=None, filtered=False):
    mode = ["--workers", str(workers)] if workers > 1 else []
    if filtered:
        mode.extend(["--glob", FILTER])
    args = ["--json", "--no-history", "--state", state, "search", "--context", ".", *mode, *QUERIES]
    if launcher:
        proc = subprocess.run([launcher, binary, *args], env=env, cwd=project, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=25, check=True)
        data, stats = proc.stdout.decode(), json.loads(proc.stderr)
        require(stats["maxrss_kib"] > 0 and stats["cpu_us"] > 0 and stats["wall_ns"] > 0,
                "No child counters")
    else:
        data, elapsed = native(binary, args, project, env)
        stats = dict(wall_ns=elapsed)
    events = [json.loads(line) for line in data.splitlines()]
    require(len(events) == 1 and events[0]["event"] == "terminal"
            and events[0]["status"] == "answered", "Incomplete Bolt search")
    result = events[0]["result"]
    selected = count // 32 if filtered else count
    require(result["files"] == selected and result["bytes"] == width * selected
            and result["omitted"] == count - selected
            and result.get("globs", []) == ([FILTER] if filtered else [])
            and not result["host_changes"] and result["view"] == "live, rechecked"
            and not result["model_calls"] and not state.exists(), "Different Bolt scope")
    require([r["query"] for r in result["results"]] == list(QUERIES), "Unstable query order")
    if workers > 1:
        require(0 < result.get("queued_file_reads", 0) <= 2*count, "No bounded read-ahead")
        stats["queued_file_reads"] = result["queued_file_reads"]
    rows = []
    for entry in result["results"]:
        require(not entry["truncated"] and entry["matches"] == len(entry["hits"]), "Partial search")
        for h in entry["hits"]:
            require(h["excerpt"].startswith(entry["query"]), "Wrong excerpt")
            rows.append((entry["query"], h["path"], h["line"], h["byte"]))
    return sorted(rows), dict(**stats, revision=result["revision"],
                              observed_us=result["observed_us"], recheck_us=result["recheck_us"])


def describe(exe, env, root):
    p = subprocess.run([exe, "--version"], env=env, cwd=root, stdin=subprocess.DEVNULL,
                       capture_output=True, check=True, text=True, timeout=15)
    # Codex declines to create PATH aliases under /tmp. We always pass the
    # absolute rg executable. No search may emit a diagnostic.
    warning = "could not create PATH aliases" in p.stderr
    require(not p.stderr or (p.stdout.startswith("codex-cli ") and warning),
            "Unexpected version diagnostic")
    return dict(version=p.stdout.splitlines()[0], path_alias_warning=warning, sha256=digest(exe))


def benchmark(args, root, out):
    project = root/"code"
    project.mkdir()
    expected = build(project, args.files, args.width, args.filtered, args.flat)
    before = fingerprint(project)
    home = root/"home"
    home.mkdir()
    env = dict(clean_env(home), CODEX_HOME=str(home))
    tools = {"bolt": args.binary.resolve(strict=True)}
    launcher = None
    driver = {}
    if args.counters:
        launcher = root/"measure"
        source = Path(__file__).with_name("measure_child.cpp")
        subprocess.run(["g++", "-std=c++23", "-O2", source, "-o", launcher], check=True, timeout=60)
        driver = dict(wait4=True, launcher=digest(source))
    else:
        tools["rg"] = Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True)
    if args.control:
        tools["control"] = args.control.resolve(strict=True)
    if args.codex:
        tools["codex"] = args.codex.resolve(strict=True)
    labels = {k: describe(p, env, root) for k, p in tools.items()}
    variants = {f"bolt{count}": count for count in args.workers}
    arms = [k for k in tools if k in {"bolt", "control"}] + list(variants)
    if not args.counters:
        arms.extend(["rg1", "rg4"])
    live = None
    startup = None
    if args.codex:
        arms.extend(["codex1", "codex4"])
    timing = {arm: [] for arm in arms}
    order = random.Random(SEED)
    revision = None
    try:
        if args.codex:
            signal.alarm(20)
            start = clock()
            live = Files(tools["codex"], project, env, {})
            live.initialize()
            startup = clock() - start
            require(live.rg == tools["rg"], "Different ripgrep binaries")
            signal.alarm(0)
        record(out, dict(schema="bolt.tree-search/3" if args.flat else "bolt.tree-search/2",
                         **({"layout": "flat"} if args.flat else {}),
                         seed=SEED, arms=arms, files=args.files,
                         width=args.width, queries=QUERIES, expected=expected, binaries=labels,
                         globs=[FILTER] if args.filtered else [],
                         selected=args.files // 32 if args.filtered else args.files,
                         source=before, script=digest(Path(__file__)), cycles=args.cycles,
                         codex_ready_ns=startup, kernel=platform.release(), arch=platform.machine(),
                         cpu=next(x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text()
                                  .splitlines() if x.startswith("model name")),
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                         affinity=sorted(os.sched_getaffinity(0)), start=environment(),
                         workers=variants, **driver))
        for trial in range(args.cycles + 1):
            for arm in order.sample(arms, len(arms)):
                if arm in ("bolt", "control") or arm in variants:
                    binary = tools["bolt" if arm in variants else arm]
                    rows, result = bolt(binary, project, env, args.files, args.width, root/"state",
                                        variants.get(arm, 1), launcher, args.filtered)
                    revision = revision or result["revision"]
                    require(revision == result["revision"], "Changed live revision")
                else:
                    cmd = rg_args(tools["rg"], int(arm[-1]), args.filtered)
                    if arm.startswith("codex"):
                        signal.alarm(20)
                        response, start = live.rpc("command/exec", command=cmd, cwd=str(project),
                                                   timeoutMs=14000,
                                                   sandboxPolicy=dict(type="readOnly", networkAccess=False))
                        elapsed = clock() - start
                        signal.alarm(0)
                        require(response["exitCode"] == 0 and not response["stderr"], "Codex rg unavailable")
                        text = response["stdout"]
                    else:
                        text, elapsed = native(cmd[0], cmd[1:], project, env)
                    rows, result = read_rg(text), dict(wall_ns=elapsed)
                require(rows == expected, f"Mismatched locations for {arm}")
                if trial:
                    timing[arm].append(result["wall_ns"])
                record(out, dict(arm=arm, trial=trial, locations=rows, **result))
            if trial % 10 == 0:
                print(f"Checked {trial}/{args.cycles} cycles on {args.files} files", flush=True)
        if live:
            signal.alarm(20)
            close(live.p)
    finally:
        if live:
            stop(live.p)
    if args.codex:
        while True:
            try:
                _, status = os.waitpid(-1, 0)
            except ChildProcessError:
                break
            require(os.waitstatus_to_exitcode(status) == 0, "Worker exited unsuccessfully")
        signal.alarm(0)
    after = fingerprint(project)
    require(before == after and all(digest(v) == labels[k]["sha256"] for k, v in tools.items()),
            "Changed inputs or tool identities")
    summary = {a: distribution(v) for a, v in timing.items()}
    record(out, dict(summary=summary, source=after, end=environment()))
    for arm, row in summary.items():
        print(f"{arm:10} median {row['p50']/1e6:8.3f} ms, p95 {row['p95']/1e6:8.3f} ms")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--control", type=Path)
    p.add_argument("--workers", type=int, action="append", choices=(2, 3, 4), default=[],
                   help="Historical worker trials only (bd1046b, 37ac8d7). Repeat for multiple counts.")
    p.add_argument("--counters", action="store_true",
                   help="Only run Bolt arms with a small wait4 launcher. No Codex or raw rg.")
    p.add_argument("--codex", type=Path, help="Optional official CLI for a disposable app-server. No model calls.")
    p.add_argument("--files", type=int, default=1024)
    p.add_argument("--flat", action="store_true", help="Exercise a single wide directory of up to 8192 siblings.")
    p.add_argument("--filtered", action="store_true",
                   help="Select one Python and one TypeScript file in every directory with an explicit basename glob.")
    p.add_argument("--width", type=int, default=512)
    p.add_argument("--cycles", type=int, default=3)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    require(not (args.counters and args.codex), "Measure child counters separately from Codex")
    if args.flat:
        require(args.files <= 8192, "Use at most 8192 siblings to fit the same bounded listing")
    if args.filtered:
        require(args.files >= 256 and args.files % 64 == 0, "Choose a multiple of 64 files, at least 256")
    require(8 <= args.files <= 25000 and 96 <= args.width <= 65536
            and args.files * args.width <= 128 * 1024 * 1024 and 1 <= args.cycles <= 500,
            "Choose 8–25,000 files, 96–65,536 bytes each, up to 128 MiB total and 1–500 trials")
    if args.codex:
        require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Linux subreaper unavailable")
        signal.signal(signal.SIGALRM, timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-tree-") as tmp, args.out.open("x") as output:
        benchmark(args, Path(tmp), output)


if __name__ == "__main__":
    main()

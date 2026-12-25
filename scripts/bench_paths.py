#!/usr/bin/env python3
"""Return all paths matching one glob. Pay for every page in a complete answer."""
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

from bench_tree import describe, digest, fingerprint, native
from compare import distribution, environment, require
from search_codex import Files
from search_fixtures import clean_env, record
from search_sessions import close, stop, timeout

SEED = 188627
GLOB = "focus*"
PAGE = 64


def names(files, matches):
    require(1 <= files <= 32768 and 0 <= matches <= min(files, 256), "Counts out of range")
    selected = {n * files // matches for n in range(matches)}
    for i in range(files):
        stem = "focus" if i in selected else "source"
        yield f"pkg{i//64:03}/{stem}_{i:06}." + ("ts" if i % 2 else "py"), i in selected


def hashed(paths):
    return hashlib.sha256("\n".join(paths).encode()).hexdigest()


def bolt(binary, project, env, matches, omitted, pinned, page):
    start = clock()
    result, calls, observed, again, revision = [], 0, 0, 0, None
    for offset in range(0, max(1, matches), page):
        args = ["--json", "files", "--context", ".", "--glob", GLOB, "--limit", str(page)]
        if offset:
            args.extend(["--offset", str(offset), "--expected-revision", revision])
        data, _ = native(binary, args, project, env)
        [event] = [json.loads(line) for line in data.splitlines()]
        require(event["schema"] == "bolt.event/1" and event["event"] == "terminal" and event["seq"] == 1
                and event["status"] == "answered" and event["exit"] == 0, "Bad event")
        r = event["result"]
        revision = revision or r["revision"]
        end = min(matches, offset + page)
        require(r["schema"] == "bolt.files/1" and r["scope"] == "." and r["globs"] == [GLOB]
                and r["files"] == matches and r["omitted"] == omitted
                and r["offset"] == offset and r["next_offset"] == end
                and r["more"] == (end < matches) and len(r["paths"]) == end - offset
                and (page <= PAGE or r["path_bytes"] == sum(map(len, r["paths"])))
                and r["view"] == "names and identities, rechecked" and r["source_bytes"] == 0
                and not r["contents_checked"] and not r["model_calls"] and not r["host_changes"]
                and revision == r["revision"] == (pinned or revision) and len(revision) == 64,
                "Wrong page, side effect, disclosure or revision change")
        result.extend(r["paths"])
        observed += r["observed_us"]
        again += r["recheck_us"]
        calls += 1
    return result, dict(ns=clock()-start, calls=calls, revision=revision, observed_us=observed, recheck_us=again)


def external(command, project, env, nonempty, client):
    if client:
        signal.alarm(20)
        reply, start = client.rpc("command/exec", command=command, cwd=str(project), timeoutMs=14000,
                                  sandboxPolicy=dict(type="readOnly", networkAccess=False))
        code, text, error = reply["exitCode"], reply["stdout"], reply["stderr"]
        signal.alarm(0)
    else:
        start = clock()
        p = subprocess.run(command, env=env, cwd=project, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=14)
        code, text, error = p.returncode, p.stdout.decode(), p.stderr
    require(code == (0 if nonempty else 1) and not error, "Unexpected rg result")
    paths = sorted(name.removeprefix("./") for name in text.splitlines())
    return paths, dict(ns=clock()-start, calls=1)


def measure(args, root, out):
    project, home = root/"project", root/"empty"
    project.mkdir()
    home.mkdir()
    env = dict(clean_env(home), CODEX_HOME=str(home))
    expected = []
    for name, selected in names(args.files, args.matches):
        path = project / name
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_bytes(b"price = 17\n")
        if selected:
            expected.append(name)
    expected.sort()
    identity = fingerprint(project)
    exes = dict(bolt=args.binary.resolve(strict=True), rg=Path(shutil.which("rg", path=env["PATH"])).resolve())
    if args.codex:
        exes["codex"] = args.codex.resolve(strict=True)
    command = [str(exes["rg"]), "--no-config", "--no-ignore", "--hidden", "--files",
               "--glob", GLOB, "--color", "never", "-j1", "--", "."]
    labels = {k:describe(exe, env, root) for k, exe in exes.items()}
    arms = list(exes)
    if args.control_page:
        arms.append("control")
    order = random.Random(SEED)
    times = {k:[] for k in arms}
    client, startup, revision = None, None, None
    try:
        if args.codex:
            signal.alarm(20)
            start = clock()
            client = Files(exes["codex"], project, env, {})
            client.initialize()
            startup = clock()-start
            require(client.rg == exes["rg"], "Different executables")
            signal.alarm(0)
        record(out, dict(schema="bolt.path-lab/1", seed=SEED, arms=arms, cycles=args.cycles,
                         files=args.files, matches=args.matches, source=identity, script=digest(Path(__file__)),
                         binaries=labels, codex_ready_ns=startup, command=command, page=args.page,
                         control_page=args.control_page,
                         output=hashed(expected), host=platform.platform(), initial=environment(),
                         cpu=next(x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                                  if x.startswith("model name")),
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for trial in range(args.cycles+1):
            for arm in order.sample(arms, len(arms)):
                if arm in ("bolt", "control"):
                    page = args.page if arm == "bolt" else args.control_page
                    paths, stats = bolt(exes["bolt"], project, env, args.matches, args.files-args.matches,
                                        revision, page)
                    revision = stats["revision"]
                else:
                    paths, stats = external(command, project, env, bool(expected), client if arm == "codex" else None)
                require(paths == expected, f"Different path output for {arm}")
                if trial:
                    times[arm].append(stats["ns"])
                record(out, dict(trial=trial, arm=arm, output=hashed(paths), **stats))
            if trial and trial % 25 == 0:
                print(f"Validated {trial}/{args.cycles} cycles", flush=True)
        if client:
            signal.alarm(20)
            close(client.p)
    finally:
        if client:
            stop(client.p)
    if args.codex:
        while True:
            try:
                _, status = os.waitpid(-1, 0)
            except ChildProcessError:
                break
            require(os.waitstatus_to_exitcode(status) == 0, "Codex worker failed")
        signal.alarm(0)
    require(identity == fingerprint(project) and all(digest(p) == labels[k]["sha256"] for k,p in exes.items()),
            "Changed fixture or tool")
    record(out, dict(summary={k:distribution(v) for k,v in times.items()}, final=environment()))


def audit(path):
    with path.open() as data:
        h = json.loads(next(data))
        arms = h["arms"]
        output = hashed(sorted(s for s,hit in names(h["files"],h["matches"]) if hit))
        base = ["bolt", "rg"] + (["codex"] if h["codex_ready_ns"] else [])
        pages = dict(bolt=h["page"])
        if h.get("control_page") is not None:
            pages["control"] = h["control_page"]
        require(h["schema"] == "bolt.path-lab/1" and h["output"] == output and h["seed"] == SEED
                and all(isinstance(p,int) and 1 <= p <= 256 for p in pages.values())
                and len(set(pages.values())) == len(pages) and 1 <= h["cycles"] <= 500
                and arms == base + (["control"] if "control" in pages else []) and set(base) == set(h["binaries"]), "Unexpected experiment configuration")
        samples = {k:[] for k in arms}
        order, revision = random.Random(SEED), None
        calls = {arm:max(1, (h["matches"]+p-1)//p) for arm,p in pages.items()}
        for trial in range(h["cycles"]+1):
            for arm in order.sample(arms, len(arms)):
                r = json.loads(next(data))
                require((r["trial"], r["arm"]) == (trial, arm) and r["output"] == output
                        and isinstance(r["ns"], int) and r["ns"] > 0 and r["calls"] == calls.get(arm, 1),
                        "Missing or reordered observation, page or output")
                if arm in pages:
                    revision = revision or r["revision"]
                    require(revision == r["revision"] and len(revision) == 64 and r["observed_us"] >= 0
                            and r["recheck_us"] >= 0, "Stale or missing revision evidence")
                if trial:
                    samples[arm].append(r["ns"])
        stats = {k:distribution(v) for k,v in samples.items()}
        final = json.loads(next(data))
        require(final["summary"] == stats and "final" in final and not data.read(), "Incomplete summary")
    for arm, v in stats.items():
        print(f"{arm:8}  p50 {v['p50']/1e6:8.3f} ms  p95 {v['p95']/1e6:8.3f} ms  {v['n']} trials")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--files", type=int, default=1024)
    parser.add_argument("--matches", type=int, default=32)
    parser.add_argument("--cycles", type=int, default=5)
    parser.add_argument("--page", type=int, default=PAGE)
    parser.add_argument("--control-page", type=int, help="Also measure another page size on the same binary")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.codex or args.out:
            parser.error("Use --audit alone")
        return audit(args.audit)
    if not args.binary or not args.out or not 1 <= args.cycles <= 500:
        parser.error("Use BINARY --out FILE and 1 to 500 cycles")
    if not 1 <= args.page <= 256 or (args.control_page is not None and
                                     (not 1 <= args.control_page <= 256 or args.control_page == args.page)):
        parser.error("Use distinct page sizes from 1 through 256")
    if args.codex:
        require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Linux subreaper unavailable")
        signal.signal(signal.SIGALRM, timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-paths-") as tmp, args.out.open("x") as output:
        measure(args, Path(tmp), output)
    audit(args.out)


if __name__ == "__main__":
    main()

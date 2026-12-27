#!/usr/bin/env python3
"""Four exact queries in a warm Bolt PTY, direct rg and a warm Codex command executor."""
import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import signal
import tempfile
from time import monotonic_ns as clock

from bench_churn import child_snapshot
from bench_lookups import fixture, name, valid
from bench_more import read_chars
from bench_ranges import source, WIDTH
from bench_tree import describe, digest, native, read_rg
from check_chat import PLAIN, receive, terminal
from compare import distribution, environment, require
from search_codex import Files
from search_fixtures import clean_env, record
from search_sessions import close, stop, timeout

SCHEMA = "bolt.chat-search/1"
PARALLEL = "bolt.chat-search/2"
SEED = 174639
LOCAL = ("four", "group")
DIRECT = ("rg1", "rg4")
CODEX = ("codex1", "codex4")


def targets(kib, files):
    lines = kib * 1024 // WIDTH
    stride = lines // files
    result = {}
    for index in [1, lines, 0, lines // 2 + 1]:
        if index:
            n, line = divmod(index-1, stride)
            term = f"value{index:08d}"
            text = source(index).removeprefix("export const ").removesuffix("\n")
            result[term] = (name(n, files), line+1, line*WIDTH+len("export const "), text)
        else:
            result["value_absent"] = None
    return result


def reference(rows, selected):
    lines = []
    for q in selected:
        item = rows[q]
        lines.append(f"{q} · {int(bool(item))} matches")
        if item:
            path, line, _, excerpt = item
            lines.append(f"  {path}:{line}  {excerpt}")
    return "\r\n".join(lines).encode() + b"\r\n"


def chat(proc, fd, arm, kib, files, rows):
    def submit(cmd):
        data = (cmd+"\r").encode()
        begin = clock()
        require(os.write(fd, data) == len(data), "Short input")
        reply = receive(fd, PLAIN, 15)
        return reply, clock()-begin

    # Both arms pay for an independent recheck on the first query.
    require(b"selection cleared" in submit("/clear")[0], "Stale selection")
    choice = "/context ." if files > 1 else "/read "+name(0, files)
    require((b"read tree" if files > 1 else name(0, files).encode()) in submit(choice)[0],
            "Selection missing")
    grouped = arm in ("group", "parallel")
    prefix = "/find-all --parallel " if arm == "parallel" else "/find-all "
    steps = [list(rows)] if grouped else [[q] for q in rows]
    revision = None
    durations, volumes = [], []
    for group in steps:
        cmd = prefix+json.dumps(group) if grouped else "/find "+group[0]
        before = read_chars(proc)
        raw, elapsed = submit(cmd)
        volumes.append(read_chars(proc)-before)
        durations.append(elapsed)
        echo, status, body = raw.split(b"\r\n", 2)
        pattern = f"Local · ([0-9a-f]{{12}}) · {files} files · {kib*1024} bytes · 0 omitted · live, rechecked"
        match = re.fullmatch(pattern.encode(), status)
        if arm == "parallel":
            report = f"3 concurrent readers · {files} files searched · {files} rechecked in parallel\r\n".encode()
            require(body.startswith(report), ("Expected two complete parallel passes", body[:180]))
            body = body[len(report):]
        require(match and echo == cmd.encode() and body == reference(rows, group)+PLAIN,
                ("Changed counts, excerpts or locations", raw[-220:]))
        revision = revision or match[1].decode()
        require(match[1].decode() == revision, "Changed revision")
    return dict(ns=sum(durations), calls_ns=durations, reads=volumes, revision=revision,
                output=hashlib.sha256(reference(rows, rows)).hexdigest(),
                process=child_snapshot(proc), **({"readers": 3, "passes": [files, files]} if arm == "parallel" else {}))


@contextmanager
def executor(tools, project, env):
    if "codex" not in tools:
        yield None, None
        return
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Linux subreaper unavailable")
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(20)
    start = clock()
    live = Files(tools["codex"], project, env, {})
    try:
        live.initialize()
        elapsed = clock()-start
        require(live.rg == tools["rg"], "Different rg executables")
        signal.alarm(0)
        yield live, elapsed
        signal.alarm(20)
        close(live.p)
    finally:
        stop(live.p)
    while True:
        try:
            _, status = os.waitpid(-1, 0)
        except ChildProcessError:
            break
        require(os.waitstatus_to_exitcode(status) == 0, "Worker failed")
    signal.alarm(0)


def search(rg, live, project, env, arm, files, rows):
    path = "." if files > 1 else name(0, files)
    cmd = [str(rg), "--no-config", "--no-ignore", "--hidden", "-nHFbo", "--color", "never",
           "--no-heading", "-j", arm[-1], *[s for q in rows for s in ("-e", q)], "--", path]
    if arm in CODEX:
        signal.alarm(20)
        response, start = live.rpc("command/exec", command=cmd, cwd=str(project), timeoutMs=14000,
                                   sandboxPolicy=dict(type="readOnly", networkAccess=False))
        elapsed = clock()-start
        signal.alarm(0)
        require(response["exitCode"] == 0 and not response["stderr"], "Codex command unavailable")
        text = response["stdout"]
    else:
        text, elapsed = native(rg, cmd[1:], project, env)
    expected = sorted((q, *info[:3]) for q, info in rows.items() if info)
    require(read_rg(text) == expected, "Changed rg matches")
    return dict(ns=elapsed, output=locations_digest(read_rg(text)))


def locations_digest(locations):
    return hashlib.sha256(json.dumps(locations, separators=(",", ":")).encode()).hexdigest()


def measure(args, root, out):
    project = root/"project"
    home = root/"home"
    project.mkdir()
    home.mkdir()
    kib, files = args.kib, args.files
    expected = fixture(kib, files, project)
    rows = targets(kib, files)
    env = dict(clean_env(home), CODEX_HOME=str(home))
    tools = {"bolt":args.binary.resolve(strict=True), "rg":Path(shutil.which("rg", path=env["PATH"])).resolve()}
    if args.codex:
        tools["codex"] = args.codex.resolve(strict=True)
    labels = {k:describe(p, env, root) for k, p in tools.items()}
    order = random.Random(SEED)
    parallel = getattr(args, "parallel", False)
    local = LOCAL+("parallel",) if parallel else LOCAL
    arms = local+DIRECT+(CODEX if args.codex else ())
    with executor(tools, project, env) as (live, startup), \
            terminal(tools["bolt"], root, ["chat", "-p", "--state", root/"private"]) as (proc, fd, start):
        receive(fd, PLAIN)
        ready = clock()-start
        record(out, dict(schema=PARALLEL if parallel else SCHEMA, seed=SEED, files=files, kib=kib, cycles=args.cycles, arms=arms,
                         fixture=expected, results=rows, binaries=labels, script=digest(Path(__file__)),
                         bolt_ready_ns=ready, codex_ready_ns=startup, kernel=platform.release(),
                         arch=platform.machine(), before=environment(), cpu=next(s.split(":")[1].strip()
                         for s in Path("/proc/cpuinfo").read_text().splitlines() if s.startswith("model name")),
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for trial in range(args.cycles+1):
            for arm in order.sample(arms, len(arms)):
                row = (chat(proc, fd, arm, kib, files, rows) if arm in local else
                       search(tools["rg"], live, project, env, arm, files, rows))
                record(out, dict(trial=trial, arm=arm, **row))
            if trial % 10 == 0:
                print(f"Checked {trial}/{args.cycles} rounds", flush=True)
        os.write(fd, b"/exit\r")
    actual = hashlib.sha256()
    for path in sorted(project.iterdir()):
        actual.update(path.name.encode())
        with path.open("rb") as f:
            for chunk in iter(lambda:f.read(65536), b""):
                actual.update(chunk)
    require(actual.hexdigest() == expected and not (root/"private").exists()
            and all(digest(p) == labels[k]["sha256"] for k, p in tools.items()), "Changed inputs")
    record(out, dict(after=environment(), source=expected, complete=True))


def audit(path):
    with path.open() as f:
        record0 = json.loads(next(f))
        files, kib, cycles = (record0[k] for k in ("files", "kib", "cycles"))
        parallel = record0["schema"] == PARALLEL
        local = LOCAL+("parallel",) if parallel else LOCAL
        arms = local+DIRECT+(CODEX if "codex" in record0["binaries"] else ())
        if parallel:
            require(files == 8192 and kib == 4096 and record0.get("script") == digest(Path(__file__)),
                    "Unknown parallel fixture or script")
        require(record0["schema"] in (SCHEMA, PARALLEL) and record0["seed"] == SEED and valid(kib, files, cycles)
                and tuple(record0["arms"]) == arms and record0["fixture"] == fixture(kib, files)
                and record0["results"] == json.loads(json.dumps(targets(kib, files)))
                and record0["bolt_ready_ns"] > 0 and bool(record0["codex_ready_ns"]) == (CODEX[0] in arms)
                and all(re.fullmatch("[0-9a-f]{64}", label["sha256"])
                        for label in record0["binaries"].values()), "Changed experiment")
        terms = targets(kib, files)
        expected = hashlib.sha256(reference(terms, terms)).hexdigest()
        locations = locations_digest(sorted((q, *v[:3]) for q,v in terms.items() if v))
        require(set(record0["binaries"]) == ({"bolt","rg","codex"} if CODEX[0] in arms else {"bolt","rg"}),
                "Missing tool identity")
        order = random.Random(SEED)
        revision = None
        size = kib*1024
        timings = {arm:[] for arm in arms}
        for trial in range(cycles+1):
            for arm in order.sample(arms, len(arms)):
                r = json.loads(next(f))
                require((trial,arm) == (r["trial"],r["arm"]) and r["ns"] > 0
                        and r["output"] == (expected if arm in local else locations), "Missing or unequal observation")
                if arm == "parallel":
                    require(r.get("readers") == 3 and r.get("passes") == [files, files],
                            "Incomplete parallel walk")
                else:
                    require("readers" not in r and "passes" not in r, "Unexpected reader report")
                if arm in local:
                    revision = revision or r["revision"]
                    count = 4 if arm == "four" else 1
                    require(re.fullmatch("[0-9a-f]{12}", revision) and r["revision"] == revision
                            and len(r["calls_ns"]) == len(r["reads"]) == count
                            and sum(r["calls_ns"]) == r["ns"] and min(r["calls_ns"]) > 0
                            and min(r["process"][k] for k in ("Pss","threads","fds","approx_hwm_kib")) > 0
                            and all(0 <= n - size*(1+(i == 0)) < min(size,65536)
                                    for i,n in enumerate(r["reads"])), "Inconsistent terminal workload")
                if trial:
                    timings[arm].append(r["ns"])
        last = json.loads(next(f))
        require(last["source"] == record0["fixture"] and last["complete"] is True
                and "after" in last and not f.read(), "Incomplete comparison")
    answer = {}
    for arm, times in timings.items():
        pairs = list(zip(timings["group"], times, strict=True))
        answer[arm] = dict(**distribution(times), group_wins=sum(a < b for a,b in pairs),
                           group_ratio=distribution([a/b for a,b in pairs]))
        if parallel:
            pairs = list(zip(timings["parallel"], times, strict=True))
            answer[arm].update(parallel_wins=sum(a < b for a, b in pairs),
                               parallel_ratio=distribution([a/b for a,b in pairs]))
    return answer


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path, nargs="?")
    p.add_argument("--codex", type=Path)
    p.add_argument("--parallel", action="store_true",
                   help="Also measure opt-in concurrent reads on 8,192 × 512-byte sources")
    p.add_argument("--files", type=int, default=1)
    p.add_argument("--kib", type=int, default=512)
    p.add_argument("--cycles", type=int, default=3)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = p.parse_args()
    if args.audit:
        if args.binary or args.codex or args.parallel:
            p.error("Use --audit FILE alone")
        result = audit(args.audit)
    else:
        if args.parallel and (args.kib, args.files) != (4096, 8192):
            p.error("--parallel requires --kib 4096 --files 8192")
        if not args.binary or not valid(args.kib, args.files, args.cycles):
            p.error("Supply BINARY --out FILE, 1–500 trials, 1/128/1024/8192 files and 64–32768 KiB total")
        with tempfile.TemporaryDirectory(prefix="bh-find-") as d, args.out.open("x") as out:
            measure(args, Path(d), out)
        result = audit(args.out)
    for arm, values in result.items():
        comparison = f"  group faster in {values['group_wins']}"
        if "parallel_wins" in values:
            comparison += f"  parallel faster in {values['parallel_wins']}"
        print(f"{arm:8} {values['n']} pairs  p50 {values['p50']/1e6:.3f} ms  p95 {values['p95']/1e6:.3f} ms"
              f"{comparison}")


if __name__ == "__main__":
    main()

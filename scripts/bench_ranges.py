#!/usr/bin/env python3
"""Read eight disjoint excerpts from one generated file with one request per tool.

Separate Bolt reads use the first revision for every subsequent call. The
local sed and optional Codex controls use a single non-shell sed command.
"""
import argparse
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
import subprocess
import tempfile
from time import monotonic_ns as clock

from bench_tree import describe, digest, native
from compare import distribution, environment, require
from search_codex import Files
from search_fixtures import clean_env, record
from search_sessions import close, stop, timeout


SEED = 778943
FILE = "events.ts"
WIDTH = 64
RANGE = 4
COUNT = 8


def selections(kib):
    lines = kib * 1024 // WIDTH
    starts = [1 + (lines - RANGE) * i // (COUNT-1) for i in range(COUNT)]
    return [(n, n+RANGE-1) for n in starts]


def source(n):
    return f"export const value{n:08d} = {n};  // approved sample".ljust(WIDTH-1) + "\n"


def reference(ranges):
    return "".join(source(i) for first,last in ranges for i in range(first, last+1))


def single(exe, args, root, env, launcher=None):
    command = ["--json", "read", FILE, *args]
    metrics = {}
    if launcher:
        proc = subprocess.run([launcher, exe, *command], cwd=root, env=env, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=25, check=True)
        data = proc.stdout.decode()
        metrics = json.loads(proc.stderr)
        require(metrics["wall_ns"] > 0 and metrics["maxrss_kib"] > 0 and metrics["cpu_us"] > 0,
                "Missing process counters")
    else:
        data, _ = native(exe, command, root, env)
    events = list(map(json.loads,data.splitlines()))
    require(len(events) == 1, "Expected one local terminal event")
    last = events[0]
    require(last["schema"] == "bolt.event/1" and last["event"] == "terminal" and last["seq"] == 1
            and last["status"] == "answered" and last["exit"] == 0, "Unexpected Bolt command")
    return last["result"], metrics


def bolt(exe, root, env, kib, ranges, serial, launcher=None):
    started = clock()
    pinned, output, seen, again = None, [], 0, 0
    args = [["--line", str(first), "--bytes", str(RANGE*WIDTH)] for first,_ in ranges] if serial else [
        ["--lines", ",".join(f"{first}-{last}" for first,last in ranges)]]
    for i, command in enumerate(args):
        if pinned:
            command.extend(["--expected-revision", pinned])
        r, counters = single(exe, command, root, env, launcher)
        pinned = pinned or r["revision"]
        require(r["schema"] == "bolt.scan/1" and r["revision"] == pinned and len(pinned) == 64
                and r["scope"] == FILE and not r["directory"] and not r["host_changes"]
                and not r["model_calls"] and r["files"] == 1 and r["bytes"] == kib*1024
                and r["view"] == "live, rechecked", "Bolt selection or identity changed")
        seen += r["observed_us"]
        again += r["recheck_us"]
        if serial:
            require(r["page"]["line"] == ranges[i][0], "Wrong start line")
            output.append(r["page"])
        else:
            require([(p["start"],p["end"]) for p in r["ranges"]] == ranges, "Wrong line intervals")
            output = r["ranges"]
    require(all(p["path"] == FILE and p["offset"] == (start-1)*WIDTH
                and p["next_offset"] == end*WIDTH and len(p["text"]) == RANGE*WIDTH
                for p,(start,end) in zip(output,ranges,strict=True)), "Wrong path or byte range")
    data = "".join(r["text"] for r in output)
    elapsed = clock()-started
    if launcher:
        require(len(args) == 1, "Expected one measured child")
        elapsed = counters.pop("wall_ns")
    return data,dict(ns=elapsed, calls=len(args), revision=pinned, observed_us=seen, recheck_us=again, **counters)


def compatibility(exes, project, env, kib):
    # Verify an old pin before timing any commands. The later trials must
    # keep the same file identity within each format as well as equal output.
    from check_port_safety import version
    previous = version(project, [FILE])

    def verify(arm, pin=None):
        args = ["--bytes", str(WIDTH)]
        if pin:
            args.extend(["--expected-revision", pin])
        result, _ = single(exes[arm], args, project, env)
        require(result["schema"] == "bolt.scan/1" and result["scope"] == FILE
                and not result["directory"] and result["files"] == 1 and result["bytes"] == kib * 1024
                and result["view"] == "live, rechecked" and result["page"]["text"] == source(1)
                and not result["model_calls"] and not result["host_changes"]
                and (not pin or result["revision"] == pin), "Broken read or revision compatibility")
        return result["revision"], result.get("revision_scheme")

    require(verify("control") == (previous, None), "Control does not implement the original scheme")
    current, scheme = verify("bolt")
    require(scheme == "bolt.live-file/2" and current != previous and
            verify("bolt", previous) == (previous, "bolt.live-scan/1") and
            verify("bolt", current) == (current, scheme), "Current and original pins must both work")
    return dict(control=previous, bolt=current)


def measure(args, root, out):
    project,home = root/"project",root/"empty"
    project.mkdir()
    home.mkdir()
    env = dict(clean_env(home), CODEX_HOME=str(home))
    filename = project / FILE
    with filename.open("x", encoding="ascii") as f:
        for n in range(1, args.kib*1024//WIDTH + 1):
            f.write(source(n))
    require(filename.stat().st_size == args.kib * 1024, "Wrong fixture size")
    identity = digest(filename)
    ranges = selections(args.kib)
    expected = reference(ranges)
    exes = dict(bolt=args.binary.resolve(strict=True))
    launcher, driver, command = None, {}, None
    if args.control:
        exes["control"] = args.control.resolve(strict=True)
        launcher = root/"measure"
        source_file = Path(__file__).with_name("measure_child.cpp")
        subprocess.run(["g++", "-std=c++23", "-O2", source_file, "-o", launcher], check=True, timeout=60)
        driver = dict(wait4=True, source=digest(source_file), executable=digest(launcher))
    else:
        exes["sed"] = Path(shutil.which("sed",path=env["PATH"])).resolve()
        if args.codex:
            exes["codex"] = args.codex.resolve(strict=True)
        command = [str(exes["sed"]), "-n", *[s for a,b in ranges for s in ["-e", f"{a},{b}p"]], "--", FILE]
    labels = {k:describe(exe,env,root) for k,exe in exes.items()}
    live = compatibility(exes, project, env, args.kib) if args.live_upgrade else None
    arms = list(exes)
    if not (args.no_serial or args.control):
        arms.append("serial")
    randomizer = random.Random(SEED)
    times = {k:[] for k in arms}
    client, startup, revision = None, None, None
    try:
        if args.codex:
            signal.alarm(20)
            start = clock()
            client = Files(exes["codex"],project,env,{})
            client.initialize()
            startup = clock()-start
            signal.alarm(0)
        record(out, dict(schema="bolt.ranges/2" if live else "bolt.ranges/1", seed=SEED, arms=arms,
                         **({"live_upgrade": live} if live else {}), cycles=args.cycles, kib=args.kib,
                         path=FILE, source=identity, script=digest(Path(__file__)), binaries=labels,
                         codex_ready_ns=startup, command=command, lines=ranges, driver=driver,
                         output_bytes=len(expected), output=hashlib.sha256(expected.encode()).hexdigest(),
                         host=platform.platform(), initial=environment(),
                         cpu=next(x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                                  if x.startswith("model name")),
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for i in range(args.cycles+1):
            for name in randomizer.sample(arms,len(arms)):
                if name in ("bolt","serial","control"):
                    exe = exes["control" if name=="control" else "bolt"]
                    text, metrics = bolt(exe, project, env, args.kib, ranges, name=="serial", launcher)
                    revision = revision or metrics["revision"]
                    require(metrics["revision"] == (live[name] if live else revision), "Rechecked file identity changed")
                elif name == "codex":
                    signal.alarm(20)
                    reply, start = client.rpc("command/exec", command=command, cwd=str(project),
                                              timeoutMs=14000, sandboxPolicy=dict(type="readOnly", networkAccess=False))
                    require(reply["exitCode"] == 0 and not reply["stderr"], "Failed Codex read")
                    text = reply["stdout"]
                    metrics = dict(ns=clock()-start,calls=1)
                    signal.alarm(0)
                else:
                    start = clock()
                    text,_ = native(command[0], command[1:], project, env)
                    metrics = dict(ns=clock()-start,calls=1)
                require(text == expected, "Wrong source bytes")
                if i:
                    times[name].append(metrics["ns"])
                record(out,dict(trial=i,arm=name,**metrics))
            if i and i%25 == 0:
                print(f"Validated {i}/{args.cycles} cycles",flush=True)
        if client:
            signal.alarm(20)
            close(client.p)
    finally:
        if client:
            stop(client.p)
    if args.codex:
        while True:
            try:
                _, status = os.waitpid(-1,0)
            except ChildProcessError:
                break
            require(os.waitstatus_to_exitcode(status) == 0, "Codex worker failed")
        signal.alarm(0)
    require(identity == digest(filename) and list(project.iterdir()) == [filename]
            and all(digest(path) == labels[k]["sha256"] for k,path in exes.items()), "Changed fixture or tool")
    record(out,dict(summary={k:distribution(v) for k,v in times.items()},final=environment()))


def audit(path, verbose=True):
    def take(data):
        raw = data.readline(65536)
        require(raw.endswith(b"\n"), "Missing, oversized or torn range measurement")
        row = json.loads(raw)
        require(isinstance(row, dict), "Range measurement must be an object")
        return row

    def identity(value):
        return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))

    with path.open("rb") as data:
        h = take(data)
        arms = h["arms"]
        require(type(h["kib"]) is int and 2 <= h["kib"] <= 32768, "File outside the supported range")
        ranges = selections(h["kib"])
        expected = reference(ranges).encode()
        original = hashlib.sha256()
        for n in range(1, h["kib"]*1024//WIDTH + 1):
            original.update(source(n).encode("ascii"))
        command = ["-n", *[s for a,b in ranges for s in ["-e", f"{a},{b}p"]], "--", FILE]
        if "control" in arms:
            require(arms == ["bolt", "control"] and set(arms) == set(h["binaries"]) and h["command"] is None
                    and h["driver"]["wait4"] is True and identity(h["driver"]["source"])
                    and identity(h["driver"]["executable"]), "Missing process measurement identity")
        else:
            require(h["command"][1:] == command and Path(h["command"][0]).name == "sed"
                    and arms == ["bolt","sed"] + (["codex"] if "codex" in h["binaries"] else [])
                                               + (["serial"] if "serial" in arms else [])
                    and not h.get("driver"), "Different comparison command")
        require(h["source"] == original.hexdigest()
                and ("codex" in arms) == (h["codex_ready_ns"] is not None)
                and all(identity(d.get("sha256")) for d in h["binaries"].values()),
                "Nonmatching source or tool command")
        live = h.get("live_upgrade")
        if "live_upgrade" in h:
            require(arms == ["bolt", "control"] and h["kib"] >= 1024 and h["schema"] == "bolt.ranges/2"
                    and isinstance(live, dict) and set(live) == set(arms)
                    and all(map(identity, live.values())) and len(set(live.values())) == 2,
                    "Invalid live version bridge")
        else:
            require(h["schema"] == "bolt.ranges/1", "Unknown range measurement")
        require(h["seed"]==SEED and type(h["cycles"]) is int and 1 <= h["cycles"] <= 500
                and [tuple(row) for row in h["lines"]] == ranges and h["path"] == FILE
                and h["output_bytes"] == len(expected) and h["output"] == hashlib.sha256(expected).hexdigest(),
                "Unexpected measurement parameters")
        randomizer = random.Random(SEED)
        samples = {k:[] for k in arms}
        revision = None
        for i in range(h["cycles"]+1):
            for arm in randomizer.sample(arms,len(arms)):
                r = take(data)
                require(type(r.get("trial")) is int and (r["trial"], r.get("arm")) == (i, arm)
                        and type(r.get("ns")) is int and r["ns"] > 0
                        and type(r.get("calls")) is int and r["calls"] == (COUNT if arm=="serial" else 1), "Missing or reordered observation")
                if "control" in arms:
                    require(all(type(r.get(k)) is int and r[k] > 0 for k in ("maxrss_kib", "cpu_us"))
                            and all(type(r.get(k)) is int and r[k] >= 0 for k in
                                    ("minor_faults", "voluntary_switches", "forced_switches")),
                            "Missing process counters")
                if arm in ("serial","bolt","control"):
                    revision = revision or r.get("revision")
                    require(identity(r.get("revision")) and r["revision"] == (live[arm] if live else revision)
                            and all(type(r.get(k)) is int and r[k] >= 0 for k in ("observed_us", "recheck_us")), "Stale or missing revision evidence")
                if i:
                    samples[arm].append(r["ns"])
        stats = {k:distribution(v) for k,v in samples.items()}
        last = take(data)
        require(last.get("summary") == stats and "final" in last and not data.read(1), "Incomplete or incorrect summary")
    if verbose:
        for arm,v in stats.items():
            print(f"{arm:8}  p50 {v['p50']/1e6:8.3f} ms  p95 {v['p95']/1e6:8.3f} ms  {v['n']} trials")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--codex", type=Path)
    group.add_argument("--control", type=Path, help="Compare two binaries with Linux wait4 counters only.")
    parser.add_argument("--live-upgrade", action="store_true",
                        help="Require large-file v2 pins and exact readback of the control's v1 pin")
    parser.add_argument("--kib", type=int, default=128)
    parser.add_argument("--cycles", type=int, default=5)
    parser.add_argument("--no-serial",action="store_true",help="Omit eight separate reads on large fixtures.")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.live_upgrade and (not args.control or args.kib < 1024):
        parser.error("Use --live-upgrade with --control and at least 1024 KiB")
    if args.audit:
        if args.binary or args.codex or args.control or args.out:
            parser.error("Use --audit alone")
        return audit(args.audit)
    if not args.binary or not args.out or not 2 <= args.kib <= 32768 or not 1 <= args.cycles <= 500:
        parser.error("Use BINARY --out FILE, 2 to 32768 KiB, and 1 to 500 cycles")
    if args.codex:
        require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Linux subreaper unavailable")
        signal.signal(signal.SIGALRM,timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-ranges-") as tmp, args.out.open("x") as output:
        measure(args,Path(tmp),output)
    audit(args.out)


if __name__ == "__main__":
    main()

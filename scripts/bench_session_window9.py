#!/usr/bin/env python3
"""Time the same historical sessions page with the two pinned Linux releases.

The older build creates the shared store. Both arms run exactly one command.
A warm-up pair is excluded. The timed interval ends when the client has received
all output and the process exits. It excludes JSON validation and store setup.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import resource
import subprocess
import sys
import tempfile
from time import monotonic_ns as now

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import audit_sessions8 as prior
import bench_session_window as window
from bench_session_window import PAGE, digest, distribution, encode, named, require, sha

SCHEMA = "bolt.paired-session-window/1"
TOOLS = {
    "control": dict(version="bh 5.0.0-alpha.8", sha256="ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"),
    "candidate": dict(version="bh 5.0.0-alpha.9", sha256="32743f7a5543e86037a1ee50c8d85c852771524986ae86a5d9d402ec4fc8451c"),
}
STAMP = dict(first_ns=window.STAMP, step_ns=window.STEP, order="submission")
DENIAL = dict(other_root=window.sessions([], True), no_history="blocked")


def drivers():
    return {**window.drivers(), HERE.name: sha(HERE)}


def schedule(cycles):
    rng = random.Random(window.SEED)
    yield 0, list(TOOLS)
    # Equal numbers of first launches for an even number of measured cycles.
    reverse = [i % 2 for i in range(cycles)]
    rng.shuffle(reverse)
    for i, swap in enumerate(reverse, 1):
        yield i, list(reversed(TOOLS)) if swap else list(TOOLS)


def summary(rows):
    result = {k: {} for k in TOOLS}
    result["paired"] = {}
    for field in ("wall_ns", "cpu_us", "stdout_bytes"):
        control, candidate = ([r["arms"][key][field] for r in rows] for key in TOOLS)
        result["control"][field] = distribution(control)
        result["candidate"][field] = distribution(candidate)
        if field == "stdout_bytes":
            continue
        ratios = [b / a for a, b in zip(control, candidate, strict=True)]
        result["paired"][field] = dict(candidate_over_control=distribution(ratios),
                                       lower=sum(r < 1 for r in ratios), tied=ratios.count(1))
    return result


def audit(r, sessions, cycles):
    prior.fields(r, "schema tools drivers seed page mtime sessions cycles workers host initial final "
                    "expected before after controls setup_ns warmup samples summary")
    require(r["schema"] == SCHEMA and r["tools"] == TOOLS and r["drivers"] == drivers()
            and encode(r["mtime"]) == encode(STAMP) and r["seed"] == window.SEED
            and r["page"] == PAGE and r["sessions"] == sessions and r["cycles"] == cycles
            and all(prior.resume.positive(r[k]) for k in ("seed", "page", "sessions", "cycles", "workers", "setup_ns"))
            and r["workers"] <= 8 and len(r["samples"]) == cycles, "Wrong release, driver or page plan")
    prior.machine(r["host"], True)
    prior.observations(r, "before", "after")
    initial = r["initial"]
    prior.fields(initial, "bytes files project_empty sha256 source_sha256")
    require(encode(initial) == encode(r["final"]) and prior.resume.positive(initial["files"])
            and initial["files"] == sessions * 2 and initial["project_empty"] is True
            and prior.resume.positive(initial["bytes"]) and initial["bytes"] > 240 * sessions
            and re.fullmatch("[a-f0-9]{64}", initial["sha256"])
            and initial["source_sha256"] == hashlib.sha256(named.SOURCE).hexdigest(), "Changed session store")
    rows = r["expected"]
    ids = {row[k] for row in rows for k in ("session", "latest")}
    require(len(rows) == PAGE and len(ids) == PAGE * 2 and all(re.fullmatch("[a-f0-9]{32}", i) for i in ids)
            and all(encode(x) == encode(dict(session=x["session"], latest=x["latest"], recorded="answered", turns=1))
                    for x in rows) and encode(r["controls"]) == encode(dict.fromkeys(TOOLS, DENIAL)),
            "Wrong historical page or controls")
    expected = digest(window.sessions(rows))
    for (index, order), trial in zip(schedule(cycles), [r["warmup"], *r["samples"]], strict=True):
        prior.fields(trial, "trial order arms")
        require(type(trial["trial"]) is int and trial["trial"] == index and trial["order"] == order
                and trial["arms"].keys() == TOOLS.keys(), "Unexpected pair or launch order")
        for arm in trial["arms"].values():
            prior.fields(arm, "launches wall_ns user_us system_us cpu_us stdout_bytes result_sha256")
            require(arm["result_sha256"] == expected and arm["launches"] == 1
                    and all(prior.resume.positive(arm[k]) for k in ("launches", "wall_ns", "cpu_us", "stdout_bytes"))
                    and all(type(arm[k]) is int and arm[k] >= 0 for k in ("user_us", "system_us"))
                    and arm["cpu_us"] == arm["user_us"] + arm["system_us"], "Wrong result or counters")
    require(encode(r["summary"]) == encode(summary(r["samples"])), "Wrong sample statistics")
    return r["summary"]


def run(binaries, root, opts):
    project, store = root / "project", root / "tasks"
    project.mkdir()
    store.mkdir(mode=0o700)
    source = project / "entry.py"
    source.write_bytes(named.SOURCE)
    env = named.clean_env(root)
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]

    def identity():
        for key, bh in binaries.items():
            require(bh.is_file() and sha(bh) == TOOLS[key]["sha256"], "Wrong Linux executable")
            version = subprocess.check_output([bh, "--version"], cwd=root, env=env, timeout=10, text=True)
            require(version.strip() == TOOLS[key]["version"], "Unexpected controller version")

    def invoke(key, *args, body=b"", code=0):
        command = [binaries[key], "--bare", "--state", store, "--json", *args]
        p = subprocess.run(command, cwd=project, env=env, capture_output=True, input=body, timeout=20)
        end = now()
        require(p.returncode == code and not p.stderr, f"{args[0]} exited {p.returncode}")
        events = [json.loads(line) for line in p.stdout.splitlines()]
        require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == i
                and (e["event"] == "terminal") == (i == len(events)) for i, e in enumerate(events, 1))
                and events[-1]["exit"] == code and events[-1]["status"] == ("blocked" if code else "answered"),
                "Incomplete terminal events")
        return events[-1], end, len(p.stdout)

    def create(_):
        sid = invoke("control", "session", "new")[0]["result"]["session"]
        r = invoke("control", "ask", "Find entry", "--provider", "session", "--session", sid,
                   "--read", "entry.py", body=named.BODY)[0]["receipt"]
        task = r["task"]
        require(all(re.fullmatch("[0-9a-f]{32}", x) for x in (task, sid)) and
                r["session"] == dict(id=sid, turn=1) and r["status"] == "answered" and
                r["provider"] == "session" and r["usage"]["decisions"] == 2 and
                len(r["references"]) == 1 and not r["host_changes"] and not r["unresolved_effects"],
                "Incorrect synthetic turn")
        named.check_index(store / f"session-{sid}.bin", sid, task)
        return task, sid

    identity()
    inputs = drivers()
    start = now()
    ordered = []
    with ThreadPoolExecutor(max_workers=opts.workers) as pool:
        for i in range(0, opts.sessions, 128):
            ordered.extend(pool.map(create, range(min(128, opts.sessions - i))))
            if len(ordered) % 2048 == 0:
                print("Prepared", len(ordered), "sessions", flush=True)
    require(len({x for pair in ordered for x in pair}) == 2 * opts.sessions, "Repeated ID")
    for i, (task, sid) in enumerate(ordered):
        for name in (task + ".bolt", f"session-{sid}.bin"):
            os.utime(store / name, ns=(window.STAMP + i * window.STEP,) * 2, follow_symlinks=False)
    source.rename(root / "removed.py")
    initial = window.inventory(store, ordered)
    setup_ns = now() - start
    expected = [dict(session=sid, latest=task, recorded="answered", turns=1)
                for task, sid in reversed(ordered[-PAGE:])]

    def measure(key):
        first = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = now()
        event, end, size = invoke(key, "sessions", "--base", project, "--limit", str(PAGE))
        last = resource.getrusage(resource.RUSAGE_CHILDREN)
        require(encode(event["result"]) == encode(window.sessions(expected)), "Wrong historical page")
        user = round((last.ru_utime - first.ru_utime) * 1e6)
        system = round((last.ru_stime - first.ru_stime) * 1e6)
        return dict(launches=1, wall_ns=end-start, user_us=user, system_us=system, cpu_us=user+system,
                    stdout_bytes=size, result_sha256=digest(event["result"]))

    host = dict(kernel=platform.release(), machine=platform.machine(), python=platform.python_version(),
                cpus=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                model=next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text()
                           .splitlines() if line.startswith("model name")))
    before = named.environment()
    pairs = [dict(trial=n, order=order, arms={k: measure(k) for k in order}) for n, order in schedule(opts.cycles)]
    after = named.environment()
    foreign = root / "other"
    foreign.mkdir()
    controls = {}
    for key in TOOLS:
        hidden = invoke(key, "sessions", "--base", foreign, "--limit", str(PAGE))[0]["result"]
        denied = invoke(key, "sessions", "--base", project, "--no-history", code=2)[0]
        require("result" not in denied, "Disabled history returned content")
        controls[key] = dict(other_root=hidden, no_history=denied["status"])
    final = window.inventory(store, ordered)
    identity()
    require(drivers() == inputs, "Driver changed")
    return dict(schema=SCHEMA, tools=TOOLS, drivers=inputs, seed=window.SEED, page=PAGE, mtime=STAMP, host=host,
                sessions=opts.sessions, cycles=opts.cycles, workers=opts.workers, setup_ns=setup_ns,
                expected=expected, controls=controls, initial=initial, final=final, before=before, after=after,
                warmup=pairs[0], samples=pairs[1:], summary=summary(pairs[1:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in TOOLS:
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--sessions", type=int, default=10000)
    parser.add_argument("--cycles", type=int, default=100)
    parser.add_argument("--workers", type=int, default=3)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--audit", type=Path)
    opts = parser.parse_args()
    require(PAGE <= opts.sessions <= 10000 and 1 <= opts.cycles <= 500 and 1 <= opts.workers <= 8, "Invalid scope")
    if opts.audit:
        require(opts.audit.is_file() and not opts.audit.is_symlink(), "Expected a regular report")
        report = window.read_report(opts.audit)
        for key, tool in TOOLS.items():
            path = getattr(opts, key)
            require(not path or (path.is_file() and sha(path) == tool["sha256"]), "Wrong release executable")
    else:
        require(platform.system() == "Linux" and platform.machine() == "x86_64"
                and opts.control and opts.candidate and not opts.out.exists(), "Choose Linux binaries and a fresh output")
        binaries = {k: getattr(opts, k).resolve(strict=True) for k in TOOLS}
        with tempfile.TemporaryDirectory(prefix="bolt-paired-sessions-") as tmp:
            report = run(binaries, Path(tmp).resolve(), opts)
    stats = audit(report, opts.sessions, opts.cycles)
    if opts.out:
        with opts.out.open("xb") as out:
            out.write(encode(dict(report, sha256=digest(report))) + b"\n")
    print(json.dumps(stats, sort_keys=True))


if __name__ == "__main__":
    main()

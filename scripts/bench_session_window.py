#!/usr/bin/env python3
"""Linux warm session navigation. Run from the Bolt root with --control BH --candidate BH --out FILE.

One warm-up and 100 seeded, randomized triples on one synthetic 10,000-session store.
Legacy review also checks freshness. Compare historical navigation only, never full recovery
or general CLI speed. Wall includes launches, collection and intermediate client processing
through the last process exit. CPU is total user + system time in reaped CLI children.
Use --audit FILE to check the evidence without running either executable.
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
import bench_named_history as named
from bench_named_history import PAGE, distribution, environment, require, sha

SCHEMA = "bolt.session-window/1"
ALPHA7 = "d12e78683e241dd3fddfec77b4e6a18f39e59f68c93c24e01d0997180823bcbf"
SEED = 5164
STAMP, STEP = 1_790_000_000_000_000_000, 1_000_000
ARMS = ("legacy", "native", "tasks")
SAFETY = dict(current=False, context_restored=False, grants_restored=0, effects_replayed=0)


def encode(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(x):
    return hashlib.sha256(encode(x)).hexdigest()


def drivers():
    return {**named.drivers(), HERE.name: sha(HERE),
            "check_codex.py": sha(named.SCRIPTS / "check_codex.py")}


def schedule(cycles):
    rng = random.Random(SEED)
    for i in range(cycles + 1):
        yield i, rng.sample(ARMS, len(ARMS))


def sessions(rows, incomplete=False):
    return dict(schema="bolt.sessions/1", sessions=rows, freshness="historical",
                window=50, incomplete=incomplete, **SAFETY)


def summary(samples):
    by_arm = {arm: [s["arms"][arm] for s in samples] for arm in ARMS}
    result = {arm: {key: distribution(r[key] for r in rows)
                    for key in ("launches", "wall_ns", "tasks_ns", "cpu_us", "stdout_bytes")}
              for arm, rows in by_arm.items()}
    result["paired"] = {}
    for arm, field in (("native", "wall_ns"), ("tasks", "tasks_ns")):
        ratios = [a[field] / b[field] for a, b in zip(by_arm[arm], by_arm["legacy"])]
        result["paired"][arm] = dict(candidate_over_control=distribution(ratios),
                                    faster=sum(r < 1 for r in ratios))
    return result


def inventory(state, ordered):
    """Check each file against its assigned rank and commit to names, modes and every byte."""
    h = hashlib.sha256()
    total = 0
    require(sum(1 for _ in state.iterdir()) == 2 * len(ordered), "Unexpected file count")
    for i, (task, sid) in enumerate(ordered):
        for name in (task + ".bolt", f"session-{sid}.bin"):
            path = state / name
            st = path.lstat()
            require(not path.is_symlink() and path.is_file() and st.st_nlink == 1 and
                    st.st_mtime_ns == STAMP + i * STEP, "Bad record or ambiguous rank")
            h.update(encode([name, st.st_mode, st.st_size, st.st_mtime_ns, sha(path)]))
            total += st.st_size
    require(not any((state.parent / "project").iterdir()) and
            (state.parent / "removed.py").read_bytes() == named.SOURCE, "Source changed")
    return dict(sha256=h.hexdigest(), files=2 * len(ordered), bytes=total, project_empty=True,
                source_sha256=hashlib.sha256(named.SOURCE).hexdigest())


def run(binaries, root, opts):
    project, state = root / "project", root / "tasks"
    project.mkdir()
    state.mkdir(mode=0o700)
    source = project / "entry.py"
    source.write_bytes(named.SOURCE)
    env = named.clean_env(root)
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]

    def invoke(which, *args, body=b"", code=0, calls=None):
        proc = subprocess.run([binaries[which], "--bare", "--state", state, "--json", *args],
                              cwd=project, env=env, capture_output=True, input=body, timeout=20)
        end = now()
        require(proc.returncode == code and not proc.stderr, f"{args[0]} exited {proc.returncode}")
        events = [json.loads(line) for line in proc.stdout.splitlines()]
        require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == i and
                (e["event"] == "terminal") == (i == len(events)) for i, e in enumerate(events, 1))
                and events[-1]["exit"] == code and events[-1]["status"] ==
                {0: "answered", 2: "blocked", 5: "stale"}[code], "Bad terminal stream")
        if calls is not None:
            calls.append((args[0], end, len(proc.stdout), code))
        return events[-1]

    def generate(_):
        sid = invoke("control", "session", "new")["result"]["session"]
        r = invoke("control", "ask", "Find entry", "--provider", "session", "--session", sid,
                   "--read", "entry.py", body=named.BODY)["receipt"]
        task = r["task"]
        require(all(re.fullmatch("[0-9a-f]{32}", x) for x in (task, sid)) and
                r["session"] == dict(id=sid, turn=1) and r["status"] == "answered" and
                r["provider"] == "session" and r["usage"]["decisions"] == 2 and
                len(r["references"]) == 1 and not r["host_changes"] and not r["unresolved_effects"],
                "Incorrect synthetic turn")
        named.check_index(state / f"session-{sid}.bin", sid, task)
        return task, sid

    def tools():
        return {k: dict(sha256=sha(p), version=subprocess.check_output(
            [p, "--version"], cwd=root, env=env, timeout=10, text=True).strip())
                for k, p in binaries.items()}

    provenance = tools()
    require(provenance["control"]["sha256"] == ALPHA7, "Expected registered alpha.7 control")
    start = now()
    ordered = []
    with ThreadPoolExecutor(max_workers=opts.workers) as pool:
        for n in range(0, opts.sessions, 128):
            ordered.extend(pool.map(generate, range(min(128, opts.sessions - n))))
            if len(ordered) % 2048 == 0:
                print("Prepared", len(ordered), "sessions", flush=True)
    require(len({x for pair in ordered for x in pair}) == opts.sessions * 2, "Repeated ID")
    # Parallel creation can reorder writes. Give each pair one unique rank in submission order.
    for i, (task, sid) in enumerate(ordered):
        for name in (task + ".bolt", f"session-{sid}.bin"):
            os.utime(state / name, ns=(STAMP + i * STEP,) * 2, follow_symlinks=False)
    source.rename(root / "removed.py")
    initial = inventory(state, ordered)
    setup_ns = now() - start
    expected = [dict(session=sid, turns=1, latest=task, recorded="answered")
                for task, sid in reversed(ordered[-PAGE:])]
    top = [x["latest"] for x in expected]

    def measure(arm):
        calls = []
        def call(*args, code=0):
            return invoke("control" if arm == "legacy" else "candidate", *args, code=code, calls=calls)

        first = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = now()
        if arm == "native":
            result = call("sessions", "--base", project, "--limit", str(PAGE))["result"]
            require(encode(result) == encode(sessions(expected)), "Wrong historical page")
            output = result["sessions"]
        else:
            page = call("tasks", "--limit", str(PAGE))["result"]
            rows = page["tasks"]
            output = [x["task"] for x in rows]
            require(page["freshness"] == "historical" and page["project_access"] is False and
                    output == top and all(r["recorded"] == "answered" and r["files"] == 1 and
                    r["intent"] == "ask" and r["provider"] == "session" and r["patch_bytes"] == 0 and
                    r["first_path"] == "entry.py" and r["pending"] is False and "session" not in r
                    for r in rows), "Wrong task page")
            if arm == "legacy":
                found = []
                for task, want in zip(output, expected):
                    r = call("review", task, code=5)["receipt"]
                    require(r["status"] == "stale" and r["task"] == task and
                            r["session"] == dict(id=want["session"], turn=1) and
                            not r["host_changes"] and not r["unresolved_effects"], "Bad stale review")
                    found.append((r["session"]["id"], task))
                output = []
                for sid, task in found:
                    opened = call("session", sid)["result"]
                    want = dict(schema="bolt.session/1", session=sid, latest=task, turns=1,
                                recorded="answered", through=1, more=False, replay="latest",
                                journals_checked=1, entries=[dict(turn=1, task=task)], **SAFETY)
                    require(encode(opened) == encode(want), "Wrong session lookup")
                    output.append({k: opened[k] for k in expected[0]})
        last = resource.getrusage(resource.RUSAGE_CHILDREN)
        user = round((last.ru_utime - first.ru_utime) * 1e6)
        system = round((last.ru_stime - first.ru_stime) * 1e6)
        return dict(launches=len(calls), wall_ns=calls[-1][1] - start,
                    tasks_ns=calls[0][1] - start if calls[0][0] == "tasks" else None,
                    stale_reviews=sum(c[3] == 5 for c in calls), stdout_bytes=sum(c[2] for c in calls),
                    user_us=user, system_us=system, cpu_us=user + system, result_sha256=digest(output))

    host = dict(kernel=platform.release(), machine=platform.machine(), python=platform.python_version(),
                cpus=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                model=next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text()
                           .splitlines() if line.startswith("model name")))
    before = environment()
    trials = [dict(trial=n, order=order, arms={a: measure(a) for a in order})
              for n, order in schedule(opts.cycles)]
    after = environment()
    # Untimed negative controls, after the timed arms and before the final integrity check.
    foreign = root / "other"
    foreign.mkdir()
    hidden = invoke("candidate", "sessions", "--base", foreign, "--limit", str(PAGE))["result"]
    denied = invoke("candidate", "sessions", "--base", project, "--no-history", code=2)
    require("result" not in denied, "Disabled history returned content")
    controls = dict(other_root=hidden, no_history=denied["status"])
    final = inventory(state, ordered)
    require(provenance == tools(), "Changed executable")
    return dict(schema=SCHEMA, drivers=drivers(), tools=provenance, host=host,
                sessions=opts.sessions, cycles=opts.cycles, workers=opts.workers, seed=SEED, page=PAGE,
                mtime=dict(first_ns=STAMP, step_ns=STEP, order="submission"), setup_ns=setup_ns,
                expected=expected, controls=controls, initial=initial, final=final, before=before,
                after=after, warmup=trials[0], samples=trials[1:], summary=summary(trials[1:]))


def audit(r, opts):
    require(r["schema"] == SCHEMA and r["drivers"] == drivers() and r["seed"] == SEED and
            r["page"] == PAGE and r["sessions"] == opts.sessions and 1 <= r["workers"] <= 8 and
            r["cycles"] == len(r["samples"]) == opts.cycles and r["setup_ns"] > 0 and
            r["mtime"] == dict(first_ns=STAMP, step_ns=STEP, order="submission") and
            r["before"]["time_ns"] <= r["after"]["time_ns"] and all(r["host"].values()), "Bad scope")
    for key in ("control", "candidate"):
        exe = getattr(opts, key)
        tool = r["tools"][key]
        version = "bh 5.0.0-alpha.7" if key == "control" else "bh 5.0.0-alpha.8"
        require(tool["version"] == version and
                re.fullmatch("[a-f0-9]{64}", tool["sha256"]) and
                (not exe or sha(exe) == tool["sha256"]) and (tool["sha256"] == ALPHA7) ==
                (key == "control"), "Unexpected executable")
    initial = r["initial"]
    require(initial == r["final"] and initial["files"] == 2 * opts.sessions and
            initial["project_empty"] is True and initial["bytes"] > opts.sessions * 240 and
            re.fullmatch("[0-9a-f]{64}", initial["sha256"]) and
            initial["source_sha256"] == hashlib.sha256(named.SOURCE).hexdigest(), "Changed fixture")
    rows = r["expected"]
    top = [x["latest"] for x in rows]
    ids = set(top + [x["session"] for x in rows])
    require(len(rows) == PAGE and len(ids) == PAGE * 2 and
            all(re.fullmatch("[a-f0-9]{32}", x) for x in ids) and
            all(x == dict(session=x["session"], latest=x["latest"], turns=1, recorded="answered")
                for x in rows) and encode(r["controls"]) == encode(dict(
                    other_root=sessions([], True), no_history="blocked")), "Bad outputs or controls")
    for (n, order), trial in zip(schedule(opts.cycles), [r["warmup"], *r["samples"]]):
        require(trial["trial"] == n and trial["order"] == order and set(trial["arms"]) == set(ARMS),
                "Altered trial schedule")
        for arm, row in trial["arms"].items():
            legacy = arm == "legacy"
            require(row["launches"] == (1 + PAGE * 2 if legacy else 1) and
                    row["stale_reviews"] == (PAGE if legacy else 0) and row["result_sha256"] ==
                    digest(top if arm == "tasks" else rows), "Incomplete navigation")
            require(all(type(row[k]) is int and row[k] > 0 for k in ("wall_ns", "stdout_bytes", "cpu_us"))
                    and all(type(row[k]) is int and row[k] >= 0 for k in ("user_us", "system_us"))
                    and row["user_us"] + row["system_us"] == row["cpu_us"], "Invalid counters")
            t = row["tasks_ns"]
            require((type(t) is int and 0 < t < row["wall_ns"]) if legacy else
                    t == (row["wall_ns"] if arm == "tasks" else None), "Bad page timing")
    require(encode(r["summary"]) == encode(summary(r["samples"])), "Summary mismatch")
    print(json.dumps(r["summary"], sort_keys=True))


def read_report(path):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "Duplicate field in session report")
        return result

    cap = 2 * 1024 * 1024
    with path.open("rb") as source:
        raw = source.read(cap + 1)
    require(0 < len(raw) <= cap, "Empty or oversized session report")
    report = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(report, dict) and report.pop("sha256", None) == digest(report),
            "Corrupted report")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("control", "candidate"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--sessions", type=int, default=10000)
    parser.add_argument("--cycles", type=int, default=100)
    parser.add_argument("--workers", type=int, default=3)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--audit", type=Path)
    opts = parser.parse_args()
    require(PAGE <= opts.sessions <= 10000 and 1 <= opts.cycles <= 500 and 1 <= opts.workers <= 8,
            "Invalid scope")
    if opts.audit:
        audit(read_report(opts.audit), opts)
        return
    require(sys.platform == "linux" and opts.control and opts.candidate and not opts.out.exists(),
            "Choose a Linux control, candidate and fresh output")
    binaries = {k: getattr(opts, k).resolve(strict=True) for k in ("control", "candidate")}
    with tempfile.TemporaryDirectory(prefix="bolt-sessions-") as tmp:
        report = run(binaries, Path(tmp).resolve(), opts)
    audit(report, opts)
    with opts.out.open("xb") as output:
        output.write(encode(dict(report, sha256=digest(report))) + b"\n")


if __name__ == "__main__":
    main()

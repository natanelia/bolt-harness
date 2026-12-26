#!/usr/bin/env python3
"""Time a warm tasks page and resolving its session IDs in a real one-turn-per-session store.
Run from the Bolt repository root on Linux. No model, account, network or project execution.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
from time import monotonic_ns as now

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from bench_history import BODY
from compare import distribution, environment, require, sha
from search_fixtures import clean_env

SCHEMA = "bolt.named-history/1"
PAGE = 10
MEASURES = ["tasks_ns", "named_ns", "reopened_ns"]
SOURCE = b"def entry(): return 1\n"


def drivers():
    return {p.name: sha(p) for p in [Path(__file__), *(SCRIPTS / x for x in (
        "bench_history.py", "compare.py", "search_fixtures.py", "measure_cli.py"))]}


def check_index(path, session, task):
    raw = path.read_bytes()
    header = b"BHS1\x01\0\0\0"
    digest = hashlib.sha256(b"bolt.session-list/1BHS1" + session.encode() + raw[8:40] +
                            raw[72:] + header[4:8]).digest()
    require(len(raw) == 120 and raw[:8] == header and raw[40:72] == digest and
            raw[72:88].hex() == task, "Session index did not bind the one expected task")


def run(bh, root, opts):
    project, state = root/"project", root/"tasks"
    project.mkdir()
    state.mkdir(mode=0o700)
    source = project/"entry.py"
    source.write_bytes(SOURCE)
    env = clean_env(root)
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    prefix = [bh, "--bare", "--state", state, "--json"]
    binary = sha(bh)

    def invoke(*args, body=b"", code=0):
        proc = subprocess.run([*prefix, *args], cwd=project, env=env, input=body,
                              capture_output=True, timeout=20)
        stop = now()
        require(proc.returncode == code and not proc.stderr, f"{args[0]} exited {proc.returncode}")
        events = [json.loads(line) for line in proc.stdout.splitlines()]
        require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == i and
                (e["event"] == "terminal") == (i == len(events)) for i,e in enumerate(events,1))
                and events[-1]["exit"] == code and events[-1]["status"] == ("stale" if code else "answered"),
                "Incomplete event stream")
        return events[-1], stop

    def create(_):
        session = invoke("session", "new")[0]["result"]["session"]
        receipt = invoke("ask", "Find entry", "--provider", "session", "--session", session,
                         "--read", "entry.py", body=BODY)[0]["receipt"]
        task = receipt["task"]
        require(re.fullmatch("[0-9a-f]{32}", task) and re.fullmatch("[0-9a-f]{32}", session) and
                receipt["session"] == {"id":session,"turn":1} and receipt["provider"] == "session" and
                receipt["usage"]["decisions"] == 2 and len(receipt["references"]) == 1 and
                not receipt["host_changes"] and not receipt["unresolved_effects"], "Wrong task")
        check_index(state/f"session-{session}.bin", session, task)
        return task, session

    t0 = now()
    records = []
    with ThreadPoolExecutor(max_workers=opts.workers) as pool:
        for n in range(0, opts.sessions, 128):
            records.extend(pool.map(create, range(min(128,opts.sessions-n))))
            if len(records) % 2048 == 0:
                print("Prepared", len(records), "one-turn sessions", flush=True)
    setup = now() - t0
    owners = dict(records)
    require(len(owners) == len(set(owners.values())) == opts.sessions, "Repeated task or session")
    source.rename(root/"removed.py")
    names = {f"{t}.bolt" for t in owners} | {f"session-{s}.bin" for s in owners.values()}

    def inventory():
        files = {p.name:(p.stat().st_mtime_ns, p.stat().st_size) for p in state.iterdir()}
        require(files.keys() == names and (root/"removed.py").read_bytes() == SOURCE
                and not any(project.iterdir()), "Changed state or project")
        return files

    original = inventory()
    top = sorted(owners, key=lambda t:(original[t + ".bolt"][0],t), reverse=True)[:PAGE]

    def measure():
        start = now()
        output, listed = invoke("tasks", "--limit", str(PAGE))
        page = output["result"]
        rows = page["tasks"]
        require(page["freshness"] == "historical" and page["project_access"] is False and
                [r["task"] for r in rows] == top and all(r["recorded"] == "answered" and
                r["first_path"] == "entry.py" and not r["pending"] and "session" not in r for r in rows),
                "Task page mismatch or changed session support")
        found = []
        for row in rows:
            event, named = invoke("review", row["task"], code=5)
            r = event["receipt"]
            require(r["session"] == dict(id=owners[row["task"]],turn=1) and r["task"] == row["task"]
                    and r["status"] == "stale" and not r["host_changes"] and not r["unresolved_effects"],
                    "Wrong session or stale source not reported")
            found.append((row["task"], r["session"]["id"]))
        for task, session in found:
            event, opened = invoke("session", session)
            require(event["result"] == dict(schema="bolt.session/1", session=session, turns=1,
                    through=1, more=False, latest=task, recorded="answered", replay="latest",
                    journals_checked=1, entries=[dict(turn=1,task=task)], grants_restored=0,
                    effects_replayed=0, current=False, context_restored=False), "Bad control recovery")
        return dict(tasks_ns=listed-start, named_ns=named-start, reopened_ns=opened-start)

    report = dict(schema=SCHEMA, binary=binary, drivers=drivers(), sessions=opts.sessions, page=PAGE,
                  cycles=opts.cycles, workers=opts.workers, setup_ns=setup, before=environment(),
                  kernel=platform.release(), machine=platform.machine(), cpus=sorted(os.sched_getaffinity(0)),
                  model=next(l.split(":",1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                             if l.startswith("model name")), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                  journal_bytes=sum(original[t+".bolt"][1] for t in owners),
                  index_bytes=sum(original[f"session-{s}.bin"][1] for s in owners.values()),
                  warmup=measure(), samples=[dict(trial=i+1, **measure()) for i in range(opts.cycles)],
                  after=environment())
    require(inventory() == original and binary == sha(bh), "Changed state or executable")
    report["summary"] = {k:distribution(r[k] for r in report["samples"]) for k in MEASURES}
    return report


def audit(r, opts):
    require(r["schema"] == SCHEMA and r["drivers"] == drivers() and
            re.fullmatch("[a-f0-9]{64}",r["binary"]) and
            (not opts.binary or r["binary"] == sha(opts.binary)) and
            r["sessions"] == opts.sessions and r["cycles"] == len(r["samples"]) == opts.cycles and
            r["page"] == PAGE and 1 <= r["workers"] <= 8 and r["index_bytes"] == 120 * opts.sessions and
            r["journal_bytes"] > r["index_bytes"] and r["setup_ns"] > 0 and
            r["before"]["time_ns"] <= r["after"]["time_ns"], "Unexpected experiment or inputs")
    for n, row in enumerate([r["warmup"],*r["samples"]]):
        require((n == 0 or row["trial"] == n) and all(type(row[k]) is int for k in MEASURES) and
                0 < row["tasks_ns"] < row["named_ns"] < row["reopened_ns"], "Incomplete sequence")
    require(r["summary"] == {k:distribution(row[k] for row in r["samples"]) for k in MEASURES},
            "Summary mismatch")
    print(json.dumps(r["summary"]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",nargs="?",type=Path)
    p.add_argument("--sessions",type=int,default=10000)
    p.add_argument("--workers",type=int,default=3)
    p.add_argument("--cycles",type=int,default=100)
    m = p.add_mutually_exclusive_group(required=True)
    m.add_argument("--out", type=Path)
    m.add_argument("--audit", type=Path)
    opts = p.parse_args()
    require(PAGE <= opts.sessions <= 10000 and 1 <= opts.cycles <= 500 and 1 <= opts.workers <= 8,
            "Invalid scope")
    if opts.audit:
        audit(json.loads(opts.audit.read_text()), opts)
        return
    require(opts.binary and not opts.out.exists() and sys.platform == "linux",
            "Choose a Linux executable and a fresh output")
    with tempfile.TemporaryDirectory(prefix="bolt-named-") as tmp:
        report = run(opts.binary.resolve(strict=True), Path(tmp).resolve(), opts)
    audit(report, opts)
    with opts.out.open("x") as stream:
        stream.write(json.dumps(report,sort_keys=True,separators=(",",":"))+"\n")


if __name__ == "__main__":
    main()

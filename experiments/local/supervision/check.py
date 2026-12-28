#!/usr/bin/env python3
"""Run private terminal fixtures or verify the recorded source pins and paired results offline."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import random
from statistics import median
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from materialize import BASE, DRIVERS, HERE, INPUTS, LOCAL, NEW, PATCH, ROOT, create, original, sha
import terminal

CONTROLLER = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
RELEASE = "f851476002b08f7a238803f95131585935c49995dd7f60f4034fd3f829d3ebd0"
METRICS = ("prompt_us", "first_us", "repeat_us", "close_us", "idle_pss_kib",
           "active_pss_kib", "parent_pss_kib", "parent_fds", "parent_cpu_ns")
CASES = (*terminal.CASES, "direct-clean", "direct-terminal-kill", "control-clean", "control-exit-error")


def pins(folder):
    scripts = (PATCH, HERE / "check.py", HERE / "materialize.py", HERE / "terminal.py",
               *(ROOT / driver for driver in DRIVERS))
    return dict(revision=BASE, controller=CONTROLLER, control=RELEASE,
                tools={f.name: sha(f) for f in scripts},
                candidate={str(path): sha(folder / path) for path in (*INPUTS, NEW)})


def reference():
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        return pins(create(Path(temp) / "source"))


def pressure():
    def sample(path):
        try:
            return Path(path).read_text().splitlines()[0]
        except OSError:
            return None

    return dict(time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                load=list(os.getloadavg()), cpu=sample("/proc/pressure/cpu"),
                memory=sample("/proc/pressure/memory"), cpu_max=sample("/sys/fs/cgroup/cpu.max"),
                memory_current=sample("/sys/fs/cgroup/memory.current"),
                memory_limit=sample("/sys/fs/cgroup/memory.max"))


def order(n):
    assert 2 <= n <= 100 and n % 2 == 0
    indices = [0, 1] * (n // 2)
    random.Random(901771).shuffle(indices)
    return indices


def measure(control, candidate, n):
    terminal.init()
    controller = control / "bh"
    assert sha(controller) == CONTROLLER and sha(control / "bh-local") == RELEASE
    for name in ("chat.py", "peer.py"):
        assert (control / LOCAL / name).read_bytes() == original(LOCAL / name)
    sources = pins(candidate)
    assert sources == reference(), "Unexpected candidate input"
    cpu = next(row.split(":", 1)[1].strip() for row in Path("/proc/cpuinfo").read_text().splitlines()
               if row.startswith("model name"))
    host = dict(cpu=cpu, affinity=sorted(os.sched_getaffinity(0)), kernel=platform.release(),
                arch=platform.machine(), python=platform.python_version())
    assert len(host["affinity"]) == 1, "Pin to one CPU with taskset"
    terminal.aborted(candidate, controller)
    cases = {}
    for name in CASES:
        released = name.startswith("control-")
        case = name.removeprefix("direct-").removeprefix("control-")
        result = terminal.run(control if released else candidate, controller, case,
                              control=released, direct=name.startswith("direct-"))
        cases[name] = result["close_us"]
    print(f"Passed {len(terminal.FRAMES)} launch protocol and {len(CASES)} PTY checks", flush=True)
    start = pressure()
    rows = []
    for index, first in enumerate(order(n), 1):
        pair = [None, None]
        for arm in (first, 1 - first):
            sample = terminal.run(candidate if arm else control, controller, "clean", control=not arm)
            pair[arm] = [sample[k] for k in METRICS]
        rows.append([first, *pair])
        if index % 25 == 0:
            print(f"{index} pairs", flush=True)
    return dict(schema="bolt.supervision-fixture/1", sources=sources, host=host, start=start,
                end=pressure(), binary=sha(candidate / "bh-local"),
                sizes=[(path / "bh-local").stat().st_size for path in (control, candidate)],
                frames=list(terminal.FRAMES), case_close_us=cases, columns=list(METRICS), rows=rows)


def summarize(report):
    assert report["schema"] == "bolt.supervision-fixture/1" and report["sources"] == reference()
    assert tuple(report["frames"]) == terminal.FRAMES
    assert tuple(report["columns"]) == METRICS and set(report["case_close_us"]) == set(CASES)
    rows = report["rows"]
    assert [first for first, _, _ in rows] == order(len(rows))
    for _, control, candidate in rows:
        assert len(control) == len(candidate) == len(METRICS)
        assert all(type(value) is int and value >= 0 for value in (*control, *candidate))
        assert control[-3:] == [0, 0, 0] and candidate[-3] > 0 and candidate[-2] >= 5
    summary = {}
    for col, key in enumerate(METRICS):
        a = [row[1][col] for row in rows]
        b = [row[2][col] for row in rows]
        p95 = math.ceil(.95 * len(rows)) - 1
        summary[key] = dict(control_p50=median(a), candidate_p50=median(b),
                            control_p95=sorted(a)[p95], candidate_p95=sorted(b)[p95],
                            paired_delta_p50=median(y - x for x, y in zip(a, b)))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("RELEASE", "CANDIDATE"))
    parser.add_argument("--record", type=Path)
    parser.add_argument("--pairs", type=int, default=100)
    parser.add_argument("--verify", type=Path, default=HERE / "fixture.json")
    args = parser.parse_args()
    if args.run:
        order(args.pairs)
        report = measure(*(folder.resolve(strict=True) for folder in args.run), args.pairs)
        report["summary"] = summarize(report)
        if args.record:
            with args.record.open("x") as target:
                fields = {k: v for k, v in report.items() if k != "rows"}
                target.write(json.dumps(fields, indent=2)[:-2] + ',\n  "rows": [\n    ')
                target.write(",\n    ".join(json.dumps(row) for row in report["rows"]))
                target.write("\n  ]\n}\n")
    else:
        if args.record:
            parser.error("--record requires --run")
        report = json.loads(args.verify.read_text())
        assert report["summary"] == summarize(report)
    print(len(report["rows"]), "paired fixture runs")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()

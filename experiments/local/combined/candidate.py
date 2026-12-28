#!/usr/bin/env python3
"""Build and compare a supervised, single-verification launcher without changing a pinned peer."""
import argparse
import json
from math import ceil
import os
from pathlib import Path
import platform
from statistics import median
import sys
import tempfile

HERE = Path(__file__).resolve().parent
WATCH = HERE.parent/"supervision"
sys.path.insert(0, str(WATCH))
import check as watch
from materialize import DRIVERS, INPUTS, LOCAL, NEW, ROOT, create, git, original, sha
from terminal import FRAMES, aborted, init, run

PIN = HERE.parent/"activation"/"verified.patch"
VERIFY = "9591d17487c7d9accb7135689c1f784f6c0fdbf2acf2cde1ed159e902453dee9"
KEYS = watch.METRICS
CHECKS = watch.CASES


def materialize(folder):
    if sha(PIN) != VERIFY:
        raise ValueError("Unexpected loader version")
    root = create(folder)
    for flags in (["--check"], []):
        git("apply", "--whitespace=error", *flags, "-", cwd=root, data=PIN.read_bytes())
    for name in ("Cargo.toml", "Cargo.lock"):
        path = root/LOCAL/"native"/name
        body = path.read_text()
        old = 'name = "bh-local"\nversion = "0.2.0"'
        if body.count(old) != 1:
            raise ValueError("Unexpected native version")
        path.write_text(body.replace(old, old.replace("0.2.0", "0.3.0")))
    return root


def hashes(root):
    return {p.as_posix(): sha(root/p) for p in (*INPUTS, NEW)}


def sources():
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        files = hashes(materialize(Path(directory)/"clean"))
    tools = (HERE/"candidate.py", WATCH/"check.py", WATCH/"materialize.py", WATCH/"terminal.py",
             WATCH/"supervision.patch", PIN, *(ROOT/p for p in DRIVERS))
    return dict(revision=watch.BASE, controller=watch.CONTROLLER, control=watch.RELEASE,
                tools={str(p.relative_to(ROOT)): sha(p) for p in tools}, candidate=files)


def summary(report):
    if (report["schema"] != "bolt.combined-launch/1" or report["source"] != sources()
            or report["columns"] != list(KEYS) or report["protocol"] != list(FRAMES)
            or set(report["cases"]) != set(CHECKS)):
        raise ValueError("Review modified inputs or skipped fixtures")
    pairs = report["rows"]
    if ([p[0] for p in pairs] != watch.order(len(pairs)) or
            any(len(row) != len(KEYS) or any(type(x) is not int or x < 0 for x in row)
                for _, *rows in pairs for row in rows) or
            any(a[-3:] != [0]*3 or b[-3] <= 0 or b[-2] < 5 for _, a, b in pairs)):
        raise ValueError("Missing trial or process")
    result = {}
    for i, name in enumerate(KEYS):
        a, b = zip(*((x[i], y[i]) for _, x, y in pairs))
        k = ceil(.95*len(a))-1
        result[name] = dict(control=[median(a), sorted(a)[k]], combined=[median(b), sorted(b)[k]],
                            paired_change=median(y-x for x,y in zip(a,b)))
    return result


def measure(control, candidate, n):
    init()
    controller = control/"bh"
    source = sources()
    if (sha(controller) != source["controller"] or sha(control/"bh-local") != source["control"] or
            any((control/LOCAL/p).read_bytes() != original(LOCAL/p) for p in ("chat.py", "peer.py"))
            or hashes(candidate) != source["candidate"]):
        raise ValueError("Unmatched control or proposed launcher")
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) != 1:
        raise ValueError("Use taskset to select one CPU")
    host = dict(kernel=platform.release(), arch=platform.machine(), python=platform.python_version(),
                cpu=next(row.split(":",1)[1].strip() for row in Path("/proc/cpuinfo").read_text().splitlines()
                         if row.startswith("model name")), cores=cpus)
    schedule = watch.order(n)
    launch = candidate/"bh-local"
    binary = sha(launch)
    aborted(candidate, controller)
    cases = {}
    for name in CHECKS:
        old = name.startswith("control-")
        kind = name.removeprefix("direct-").removeprefix("control-")
        row = run(control if old else candidate, controller, kind,
                  control=old, direct=name.startswith("direct-"))
        cases[name] = row["close_us"]
    print(f"Passed {len(FRAMES)} launch protocol and {len(cases)} terminal checks", flush=True)
    start = watch.pressure()
    rows = []
    for i, first in enumerate(schedule, 1):
        pair = [None, None]
        for choice in (first, 1-first):
            data = run(candidate if choice else control, controller, "clean", control=choice == 0)
            pair[choice] = [data[k] for k in KEYS]
        rows.append([first, *pair])
        if i % 20 == 0:
            print(i, "pairs", flush=True)
    if sha(launch) != binary or hashes(candidate) != source["candidate"]:
        raise ValueError("Launcher changed during evaluation")
    return dict(schema="bolt.combined-launch/1", source=source, binary=binary,
                sizes=[(control/"bh-local").stat().st_size, launch.stat().st_size],
                host=host, protocol=list(FRAMES), cases=cases, start=start, end=watch.pressure(),
                columns=list(KEYS), rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--prepare", type=Path)
    which.add_argument("--run", nargs=2, type=Path, metavar=("CONTROL", "CANDIDATE"))
    which.add_argument("--verify", type=Path, default=HERE/"terminal.json")
    parser.add_argument("--pairs", type=int, default=100)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    if bool(args.run) != bool(args.record):
        parser.error("Use --run and --record together")
    if args.prepare:
        print(materialize(args.prepare)/LOCAL/"native")
        return
    if args.run:
        row = measure(*(f.resolve(strict=True) for f in args.run), args.pairs)
        row["summary"] = summary(row)
        with args.record.open("x") as target:
            target.write(json.dumps({k:v for k,v in row.items() if k!="rows"}, indent=2)[:-2] + ',\n  "rows": [\n    ')
            target.write(",\n    ".join(json.dumps(r) for r in row["rows"]) + "\n  ]\n}\n")
    else:
        row = json.loads(args.verify.read_text())
        if row["summary"] != summary(row):
            raise ValueError("Incorrect summary")
    print(len(row["rows"]), "pairs", json.dumps(row["summary"]))


if __name__ == "__main__":
    main()

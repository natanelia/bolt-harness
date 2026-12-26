#!/usr/bin/env python3
"""Sample the controller while its two offline Python checks run in private guests on Linux."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from unittest.mock import patch

import bench_layout as layout
import bench_residency
import compare
from compare import ROOT, distribution, environment, require, sha, tree
from search_fixtures import record

SCHEMA = "bolt.layout.guest/1"
INTERVAL = 0.25


class Observer:
    """Observe only the controller started by compare.guest, never its children or the daemon."""

    DEVNULL = subprocess.DEVNULL

    def __init__(self):
        self.samples = []
        self.observed = False

    def run(self, cmd, **options):
        if "explain" in cmd:
            return subprocess.run(cmd, **options)
        require(not self.observed and "fix" in cmd and options.get("capture_output")
                and set(options) == {"input", "capture_output", "timeout"}, "Unexpected invocation")
        self.observed = True
        payload = options["input"]
        begin = time.monotonic()
        deadline = begin + options["timeout"]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(cmd, options["timeout"])
                    try:
                        stdout, stderr = p.communicate(payload, timeout=min(remaining, INTERVAL))
                        return subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)
                    except subprocess.TimeoutExpired:
                        # communicate resumes draining the same child and any
                        # remaining part of the initial input on the next call.
                        payload = None
                        if p.poll() is None:
                            try:
                                row = layout.snapshot(p, bench_residency.measure)
                            except (ValueError, OSError):
                                if p.poll() is None:
                                    raise
                            else:
                                row["elapsed_ms"] = round((time.monotonic() - begin) * 1000)
                                self.samples.append(row)
            except BaseException:
                if p.poll() is None:
                    p.kill()
                p.communicate()
                raise


def measure(programs, pairs, out):
    work = ROOT / "examples" / compare.CASES["agent"][0]
    first = tree(work)
    identities = {k: sha(v) for k, v in programs.items()}
    require(len(set(identities.values())) == len(programs), "Identical controllers")
    with out.open("x", encoding="utf-8") as stream:
        record(stream, dict(schema=SCHEMA, pairs=pairs, binaries=identities, interval_ms=round(INTERVAL * 1000),
                            before=environment(), script=sha(Path(__file__)),
                            driver=sha(Path(compare.__file__)), sampler=sha(Path(layout.__file__))))
        for cycle in range(pairs):
            for arm in (layout.ARMS if cycle % 2 == 0 else layout.ARMS[::-1]):
                require(tree(work) == first and sha(programs[arm]) == identities[arm], "Inputs changed")
                probe = Observer()
                # Preserve state on any unexpected result, including lost acknowledgement.
                with tempfile.TemporaryDirectory(prefix="bolt-guest-pss-") as home:
                    state = Path(home) / "state"
                    try:
                        with patch.object(compare, "subprocess", probe):
                            row = compare.guest(programs[arm], work, state, "agent")
                        record(stream, dict(cycle=cycle, arm=arm, readings=probe.samples, result=row))
                        require(row["status"] == "verified" and row["status_code"] == 0 and probe.samples
                                and tree(work) == first and sha(programs[arm]) == identities[arm],
                                "Incomplete delivery or changed inputs")
                    except BaseException:
                        if state.exists():
                            hold = Path(tempfile.mkdtemp(prefix="bh-interrupted-", dir=state.parent.parent)) / "state"
                            state.rename(hold)
                            print("Preserved for review", hold, flush=True)
                        raise
        record(stream, dict(after=environment()))


def audit(path):
    cases = {k: [] for k in layout.ARMS}
    seen = set()
    fixture = json.loads((ROOT / "evidence/release/python-fix.jsonl").read_bytes().splitlines()[-1])["receipt"]
    with path.open("rb") as stream:
        head = json.loads(next(stream))
        require(head["schema"] == SCHEMA and head["interval_ms"] == round(INTERVAL * 1000)
                and type(head["pairs"]) is int and 1 <= head["pairs"] <= 10
                and set(head["binaries"]) == set(layout.ARMS) and len(set(head["binaries"].values())) == 2,
                "Bad header")
        for cycle in range(head["pairs"]):
            for arm in (layout.ARMS if cycle % 2 == 0 else layout.ARMS[::-1]):
                detail = json.loads(next(stream))
                task, readings = detail["result"], detail["readings"]
                require(detail["arm"] == arm and detail["cycle"] == cycle
                        and task["task"] not in seen and task["status"] == "verified"
                        and task["status_code"] == 0 and not task["reasons"] and task["pss_sample_kib"] > 0
                        and task["checks"] == task["guest_attempts"] == 2 and task["decisions"] == 3
                        and task["guest_profile"] == "linux-amd64/qemu-checkpoint/1"
                        and task["patch"] == fixture["patch_digest"] and task["base"] == fixture["base"]
                        and task["revision"] == fixture["candidate"]
                        and task["observable"] == [fixture[k]["observed_digest"] for k in ("before", "after")]
                        and [s["operation"] for s in task["spans"]] == ["baseline", "candidate"]
                        and task["skips"] == [0, 0] and task["failures"] == [[], []], "Changed repair")
                seen.add(task["task"])
                require(len(readings) > 2, "Missing readings")
                previous = 0
                for r in readings:
                    require(previous < r["elapsed_ms"] <= task["process_us"] / 1000 + 1
                            and all(type(r[k]) is int and r[k] >= 0 for k in
                                    (*bench_residency.FIELDS, "text", "data", "other"))
                            and r["text"] and r["data"] and 0 < r["Pss"] <= r["Rss"]
                            and 0 <= r["Pss"] - r["Pss_Anon"] - r["Pss_File"] - r["Pss_Shmem"] <= 3
                            and abs(r["Pss"] - r["text"] - r["data"] - r["other"]) <= 64,
                            "Inconsistent samples")
                    previous = r["elapsed_ms"]
                # One observation per task. Longer guests should not receive extra weight.
                cases[arm].append(max(readings, key=lambda r: r["Pss"]))
        require(set(json.loads(next(stream))) == {"after"} and not stream.read(1), "Missing end or extra data")
    for arm, rows in cases.items():
        print(arm, len(rows), "median of highest observed controller PSS samples, KiB",
              {k: distribution(r[k] for r in rows)["p50"]
               for k in ("Pss", "Pss_Anon", "Pss_File", "text", "data", "other")})
    return cases


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("control", type=Path, nargs="?")
    cli.add_argument("trial", type=Path, nargs="?")
    cli.add_argument("--out", type=Path)
    cli.add_argument("--pairs", type=int, default=2)
    cli.add_argument("--audit", type=Path)
    args = cli.parse_args()
    if args.audit and not (args.control or args.trial or args.out):
        return audit(args.audit)
    if not (args.control and args.trial and args.out and not args.audit and 1 <= args.pairs <= 10):
        cli.error("Use --audit INPUT or CONTROL TRIAL --out OUTPUT [--pairs 1..10]")
    os.umask(0o077)
    measure({arm: getattr(args, arm).resolve(strict=True) for arm in layout.ARMS}, args.pairs, args.out)
    audit(args.out)


if __name__ == "__main__":
    main()

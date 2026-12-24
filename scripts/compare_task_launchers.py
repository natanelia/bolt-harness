#!/usr/bin/env python3
"""Run paired, offline CPython repairs against one Bolt executable.

Default to one pair. Add --cycles N for alternating order and --case checks
for external diffs. Use --replay on already captured evidence without a VM.
"""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import time

import check_dedent as demo
from compare import ROOT, environment, require, sha, terminal, tree


ARMS = ("per_check", "per_task")
CASES = {"repair": ["repair"], "checks": ["codex", "stale", "collapse", "upstream"]}
SEED = 59250


def order(cycles, case_set):
    # Block by cycle, reverse each task's order on its next pair.
    rng = random.Random(SEED)
    first = {case: rng.randrange(2) for case in CASES[case_set]}
    for cycle in range(cycles):
        for case in CASES[case_set]:
            for index in (0, 1):
                yield cycle, case, ARMS[(cycle + index + first[case]) % 2]


def arguments(case, arm):
    scope = ["--base", demo.FIXTURE, "--file", demo.ENTRY, "--contract",
             demo.FIXTURE/"acceptance.json", "--timeout", "240"]
    if arm == "per_task":
        scope.append("--task-launcher")
    if case == "repair":
        return (["fix", demo.GOAL, "--provider", "session", "--explain-change",
                 "--max-decisions", "4", "--max-edits", "2", *scope],
                b"".join(json.dumps(a).encode() + b"\n" for a in demo.actions()))
    patch = "collapse" if case == "stale" else case
    args = ["check", "--patch", demo.FIXTURE/(patch+".patch"), *scope]
    if case == "stale":
        args.extend(["--expected-revision", "0"*64])
    return args, b""


def check_trace(receipt, trace, recovery, arm, grades):
    require(trace[-1]["receipt"] == receipt, "Trace changed the receipt")
    n = receipt["usage"]["guest_attempts"]
    require(n > 0 and len(grades) == n, "Incomplete inventory")
    holding = arm == "per_task"
    timings = [e["data"] for e in trace if e.get("operation") == "timing"]
    starts = [s for s in timings if s["operation"] in ("baseline", "candidate")]
    opened = [s for s in timings if s["operation"] == "launcher_open"]
    closed = [s for s in timings if s["operation"] == "launcher_cleanup"]
    require(len(starts) == n and len(opened) == len(closed) == int(holding), "Unexpected starts or holds")
    intervals = receipt["critical_path"]["guest_host_intervals"]
    require(intervals["samples"] == n and intervals["restarts"] == (n-1 if holding else 0),
            "Restart count drift")
    history = recovery[-1]["result"]
    require(recovery[-1]["exit"] == 0 and history["state"] == "complete"
            and history["task"] == receipt["task"] and history["recorded"] == receipt["status"]
            and history["effects_replayed"] == history["grants_restored"] == 0
            and not history["more"] and history["pending"] is None and history["launcher"] is None,
            "Incomplete durable state")
    events = history["events"]
    intents = [row for row in events if row["kind"] == "intent"]
    identifiers = [s["metrics"]["effect_id"] for s in starts]
    require(len(set(identifiers)) == n and identifiers == [row["effect"] for row in intents]
            == [row["effect"] for row in events if row["kind"] == "settled"]
            and all(i["operation"] == "guest" for i in intents), "Lost guest intent")
    for i, (s, grade, intent) in enumerate(zip(starts, grades, intents, strict=True)):
        m = s["metrics"]
        guest = m["guest"]
        restart = holding and i > 0
        require(grade["revision"] == s["revision"] == intent["revision"]
                and s["outcome"] == "complete" and m["command_exit"] == m["driver_exit"] == 0
                and m["qemu_elapsed_us"] > 0 and not m["truncated"]
                and guest.get("restarted", False) == restart
                and (guest.get("create_us") is None) == restart
                and (guest.get("restart_check_us") is not None) == restart
                and guest["attach_us"] > 0 and guest["cleanup_us"] > 0, "Invalid start or evidence")
    hold = [r for r in events if r["kind"] in ("launcher", "retired")]
    if holding:
        require([s["kind"] for s in hold] == ["launcher", "retired"]
                and hold[0]["effect"] == hold[1]["effect"] == opened[0]["metrics"]["effect_id"]
                == closed[0]["metrics"]["effect_id"] and hold[0]["effect"] not in identifiers
                and hold[0]["sequence"] < intents[0]["sequence"] <= intents[-1]["sequence"]
                < hold[1]["sequence"] < history["watermark"]
                and opened[0]["outcome"] == closed[0]["outcome"] == "complete"
                and opened[0]["finish_us"] <= starts[0]["start_us"]
                and starts[-1]["finish_us"] <= closed[0]["start_us"]
                and (receipt["first_eligible_us"] is None
                     or closed[0]["finish_us"] <= receipt["first_eligible_us"]),
                "Cleanup or hold order changed")
    else:
        require(not hold, "Unexpected launcher hold")


def equivalent(left, right):
    for key in ("status", "provider", "base", "candidate", "checker", "runner", "guest_profile",
                "contract", "patch_digest", "before", "after", "answer", "usage"):
        require(left[key] == right[key], f"Different {key}")


def verify(folder, case, arm):
    rows = terminal((folder/"run.jsonl").read_bytes())
    r = demo.inspect(rows, case)
    require(r["limits"].get("task_launcher", False) == (arm == "per_task")
            and rows[0]["limits"] == r["limits"], "Missing plan or wrong arm")
    if case != "stale":
        trace = terminal((folder/"explain.jsonl").read_bytes(), r["task"])
        recovery = terminal((folder/"recover.jsonl").read_bytes())
        grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
        check_trace(r, trace, recovery, arm, grades)
    return r


def execute(binary, folder, case, arm):
    folder.mkdir(mode=0o700)
    def invoke(label, args, data=b""):
        start = time.monotonic_ns()
        p = subprocess.run([binary, "--json", "--state", folder/"state", *args],
                           cwd=folder, env=dict(PATH=os.defpath, HOME=str(folder), NO_COLOR="1"),
                           input=data, capture_output=True, timeout=320)
        elapsed = (time.monotonic_ns() - start)//1000
        (folder/(label+".jsonl")).write_bytes(p.stdout)
        rows = terminal(p.stdout)
        require(p.returncode == rows[-1]["exit"] and not p.stderr, "Unconfirmed process outcome")
        return rows, elapsed

    args, script = arguments(case, arm)
    rows, wall_us = invoke("run", args, script)
    r = demo.inspect(rows, case)
    if case != "stale":
        for cmd in ("explain", "recover"):
            invoke(cmd, [cmd, r["task"]])
    return wall_us


def run(binary, out, case_set, cycles):
    demo.inputs()
    identity, source = sha(binary), tree(demo.FIXTURE)
    out.mkdir(mode=0o700, exist_ok=False)
    with (out/"results.jsonl").open("x") as log:
        def save(row):
            print(json.dumps(row, sort_keys=True, separators=(",", ":")), file=log, flush=True)

        save(dict(schema="bolt.launchers/1", seed=SEED, cases=case_set, cycles=cycles,
                  binary=identity, script=sha(Path(__file__)), fixture=demo.PINNED,
                  start=environment(), provider_calls=0, human_review_ms=None))
        for cycle, case, arm in order(cycles, case_set):
            label = f"{cycle}-{case}-{arm}"
            dest = out/label
            print("Starting", label, flush=True)
            wall = execute(binary, dest, case, arm)
            r = verify(dest, case, arm)
            require(sha(binary) == identity and tree(demo.FIXTURE) == source, "Changed fixture or executable")
            save(dict(cycle=cycle, case=case, arm=arm, **demo.brief(r, wall),
                      intervals=r["critical_path"]["guest_host_intervals"], checker=r["checker"],
                      patch=r["patch_digest"], base=r["base"], contract=r["contract"],
                      runner=r["runner"], command_digest=sha(dest/"run.jsonl")))
            print(r["status"], f"{wall/1e6:.3f} s", flush=True)
        save(dict(end=environment()))
    replay(out)


def replay(out):
    rows = [json.loads(line) for line in (out/"results.jsonl").read_text().splitlines()]
    header, footer = rows[0], rows[-1]
    require(header["schema"] == "bolt.launchers/1" and header["fixture"] == demo.PINNED
            and header["seed"] == SEED and "end" in footer, "Missing run boundaries")
    combined = {}
    for row, (cycle, case, arm) in zip(rows[1:-1], order(header["cycles"], header["cases"]), strict=True):
        dest = out/f"{cycle}-{case}-{arm}"
        r = verify(dest, case, arm)
        require((row["cycle"], row["case"], row["arm"]) == (cycle, case, arm)
                and row["command_digest"] == sha(dest/"run.jsonl")
                and row["intervals"] == r["critical_path"]["guest_host_intervals"]
                and row["checker"] == r["checker"] and row["patch"] == r["patch_digest"]
                and all(row[k] == r[k] for k in ("base", "contract", "runner"))
                and all(row[k] == v for k, v in demo.brief(r, row["wall_us"]).items()),
                "Trial summary does not match its receipt")
        combined.setdefault((cycle, case), {})[arm] = (r, row["wall_us"])
    ratios = {}
    for (_, case), pair in combined.items():
        equivalent(pair[ARMS[0]][0], pair[ARMS[1]][0])
        ratios.setdefault(case, []).append(pair[ARMS[1]][1]/pair[ARMS[0]][1])
    for case, costs in ratios.items():
        print(case, len(costs), "paired trials, median observed time ratio", round(statistics.median(costs), 4))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", nargs="?", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", choices=tuple(CASES), default="repair")
    p.add_argument("--cycles", type=int, default=1, choices=range(1, 101), metavar="1..100")
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.replay:
        require(not args.binary, "Omit the binary on replay")
        replay(args.out.resolve(strict=True))
    else:
        require(args.binary is not None, "Supply a release binary")
        require(not args.out.resolve().is_relative_to(ROOT.resolve()), "Use fresh storage outside the checkout")
        run(args.binary.resolve(strict=True), args.out.resolve(), args.case, args.cycles)

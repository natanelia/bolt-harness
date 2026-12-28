#!/usr/bin/env python3
"""Replay the eight independent sibling tasks with the preregistered private projection."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "fresh-sandbox"
sys.path.insert(0, str(LAB))
import run as base
import grade as rubric
from worker import InvalidMethod, require, sha
from grade import wire

PIN = "ca9e32b00c3816f4741b48eb89e8f46a540b5c51017b7d8e8a730fa785899064"
GUARD = "fdd980e4abe375efb9d16edbba501d197f7120d779be124ae1563f5c160e229c"
ADAPTER = HERE / "adapter.py"
GUARDS = HERE.parent / "named-file/adapter.py"
DRIVERS = (Path(__file__).resolve(), HERE / "study_worker.py", ADAPTER, GUARDS, HERE / "TRANSFER.md")
original = base.worker


def worker(*args):
    argv = original(*args)
    boundary = argv.index("--")
    require(argv[-1] == "worker.py", "Different isolated invocation")
    argv[-1] = "study_worker.py"
    mounts = [(HERE / "study_worker.py", "study_worker.py"), (ADAPTER, "adapter.py"), (GUARDS, "validator.py")]
    argv[boundary:boundary] = [arg for path, name in mounts for arg in ("--ro-bind", path, "/worker/" + name)]
    return argv


def header(cpus, script):
    native = bool(script)
    base.pin(GUARDS, GUARD, 256 << 10)
    base.pin(ADAPTER, PIN, 256 << 10)
    control, _ = base.load_script(LAB / "scripted.jsonl")
    result = base.configuration(cpus, script, PIN if native else None)
    result["drivers"].update({str(path.relative_to(base.ROOT)): base.file_sha(path) for path in DRIVERS})
    result.update(schema="bolt.private-transfer/1", reference=control,
                  order=[pair for pair in result["order"] if pair[1] == ("candidate" if native else "scripted")])
    require(len(result["order"]) == len(base.CASES) == 8, "Missing fresh tasks")
    return result


def grade(row, name, arm, reference, opening):
    """Preserve the original independent grade. Separate controller and decoder identities."""
    raw = row["steps"]
    require(type(raw) is list and 1 <= len(raw) <= base.STEPS, "Wrong decisions")
    projected = []
    for step in raw:
        rubric.check_note(step["controller"])
        rubric.check_note(step["expected"])
        start, planned = step["controller"], step["expected"]
        require(start == planned or (start["messages"] != planned["messages"] and start["grammar"] != planned["grammar"]
                                     and start["bytes"] > planned["bytes"]), "Invalid projection")
        require("offered" not in step or step["offered"] == planned, "Different decoder input")
        projected.append({k: v for k, v in step.items() if k != "controller"})
    require(raw[0]["controller"] == reference and (not opening or opening == raw[0]["expected"]),
            "Changed source prompt or first presentation")
    require((arm == "scripted") == (opening is None), "Missing projected opening")
    if arm == "scripted":
        require(all(s["expected"] != s["controller"] for s in raw), "Missing intervention on a scripted task")
    return rubric.grade(dict(row, steps=projected), name, arm, opening)


def summary(config, rows, beginnings):
    _, reference = base.load_script(LAB / "scripted.jsonl")
    results, lost, outcomes = [], [], {}
    require(len(rows) == len(config["order"]), "Missing observation")
    for (name, arm), row in zip(config["order"], rows, strict=True):
        if "incident" in row:
            require(arm == "candidate" and set(row) == {"case", "arm", "incident", "attempt_us"}
                    and row["case"] == name and row["arm"] == arm and rubric.integer(row["attempt_us"], 1)
                    and row["incident"] == "peer_terminated_early", "Invalid interruption")
            lost.append(row)
            outcomes[name] = "lost"
            continue
        score = grade(row, name, arm, reference[name], beginnings.get(name))
        results.append((row, score))
        outcomes[name] = ("delivered" if score["delivered"] else "unfinished" if score["exact_patch"]
                          else "wrong_draft" if row["usage"]["edits"] else "miss")
    require(results and len({r["task"] for r, _ in results}) == len(results), "Duplicate or missing evidence")
    report = rubric.counts(results)
    decisions = [s for r, _ in results for s in r["steps"]]
    observed = [s for s in decisions if "offered" in s]
    active = observed if beginnings else decisions
    report.pop("changed_grammars")  # expected now describes the planned decoder input
    report.update(outcomes=outcomes, attempted=len(rows), lost=len(lost),
                  lost_us=sum(row["attempt_us"] for row in lost),
                  compact=sum(s["controller"] != s["expected"] for s in active),
                  controller_bytes=sum(s["controller"]["bytes"] for s in active),
                  presented_bytes=sum(s["expected"]["bytes"] for s in active),
                  peak_peer_rss_kib=max((s["result"]["peak_rss_kib"] for s in decisions if "result" in s), default=None),
                  peak_controller_pss_kib=max((r["peak_pss_kib"] for r, _ in results if r["peak_pss_kib"]), default=None),
                  digest=sha(b"".join(map(wire, [config, *rows]))))
    return report


def audit(path, script=None, openings=None):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2 << 20, "Invalid recording")
    data = path.read_bytes().splitlines(keepends=True)
    require(len(data) == 10 and all(0 < len(raw) <= base.MAX_LINE for raw in data), "Wrong sample size")
    parsed = [json.loads(raw) for raw in data]
    require(list(map(wire, parsed)) == data, "Ambiguous sample")
    config, *rows, report = parsed
    require(wire(header(config["cpus"], script)) == wire(config), "Changed program or study")
    require(wire(summary(config, rows, openings or {})) == wire(report), "Changed evidence")
    return report, rows


def preflight(path):
    initial = base.file_sha(path)
    _, rows = audit(path)
    require(base.file_sha(path) == initial, "Changed controls")
    return initial, {row["case"]: row["steps"][0]["expected"] for row in rows}


def capture(args, script, beginnings):
    base.pin(args.binary, base.BH, 16 << 20)
    actual = args.gguf.resolve(strict=True) if args.gguf else None
    require(bool(actual) == bool(script), "Native runs require successful scripted preflight")
    if actual:
        base.pin(actual, base.MODEL, 2 << 30)
    adapter = base.approval(ADAPTER, PIN)
    cpus = sorted(os.sched_getaffinity(0))
    config = header(cpus, script)
    _, reference = base.load_script(LAB / "scripted.jsonl")
    base.worker = worker
    rows = []
    with args.capture.open("xb", buffering=0) as stream:
        def put(record):
            raw = wire(record)
            require(len(raw) <= base.MAX_LINE and stream.write(raw) == len(raw), "Missing observation")
        put(config)
        for i, (name, arm) in enumerate(config["order"], 1):
            start = time.monotonic_ns()
            try:
                row = base.trial(args.binary, name, arm, actual, adapter)
            except InvalidMethod as e:
                if str(e) != "Peer terminated early" or not actual:
                    raise
                row = dict(case=name, arm=arm, incident="peer_terminated_early",
                           attempt_us=(time.monotonic_ns() - start) // 1000)
            else:
                grade(row, name, arm, reference[name], beginnings.get(name))
            rows.append(row)
            put(row)
            print(f"{i}/8 recorded", file=sys.stderr, flush=True)
        require(wire(config) == wire(header(cpus, script)) and base.file_sha(args.binary) == base.BH
                and (not actual or base.file_sha(args.scripted) == script), "Changed inputs")
        put(summary(config, rows, beginnings))
    return audit(args.capture, script, beginnings)[0]


def main():
    args = argparse.ArgumentParser(description=__doc__)
    op = args.add_mutually_exclusive_group(required=True)
    op.add_argument("--capture", type=Path)
    op.add_argument("--audit", type=Path)
    args.add_argument("--binary", type=Path)
    args.add_argument("--gguf", type=Path)
    args.add_argument("--scripted", type=Path)
    options = args.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode, "Use python3 -IB")
    script, beginnings = preflight(options.scripted) if options.scripted else (None, {})
    if options.audit:
        return audit(options.audit, script, beginnings)[0]
    require(options.binary and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Use Linux with child subreapers")
    return capture(options, script, beginnings)


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True))

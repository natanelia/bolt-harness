#!/usr/bin/env python3
"""Offline consistency checks for alpha.7 recovery samples. Run from the Bolt root."""
import argparse
import json
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from audit_offline import LAB, binary_id, sha
from compare import distribution, require
from bench_named_history import drivers, SCHEMA as NAMED, MEASURES

COUNT = 100
ARCHIVE = SCRIPTS.parent / "evidence/development/terminal"
CHECKPOINT_NEGATIVES = ["earliest_entry", "short_tail", "complete_entry_missing",
                        "task_torn", "earliest_task_torn_on_full_replay"]
TASK_CONTROLS = ("fresh_insert", "torn_withheld", "restored", "in_place_rerank", "tied_names", "removal")
FIELDS = ("wall_ns", "cpu_us", "maxrss_kib", "minor_faults", "voluntary_switches", "forced_switches")


def load(path):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), "Duplicate field")
        return obj
    limit = 512 * 1024
    with path.open("rb") as src:
        raw = src.read(limit + 1)
    require(0 < len(raw) <= limit, "Invalid sample size")
    return json.loads(raw, object_pairs_hook=unique)


def positive(n):
    return type(n) is int and n > 0


def windows(r, *keys):
    times = [r[k]["time_ns"] for k in keys]
    require(all(positive(n) for n in times) and times == sorted(times)
            and len({r[k]["memory_limit"] for k in keys}) == 1, "Invalid observation windows")


def summary(rows, metrics):
    require(len(rows) == COUNT and all(set(r) == set(metrics) and
            all(type(r[k]) is int and r[k] >= 0 for k in metrics) and
            all(positive(r[k]) for k in metrics if k.endswith("_ns") or k == "maxrss_kib")
            for r in rows), "Missing or malformed samples")
    return {k:distribution(r[k] for r in rows) for k in metrics}


def session(r, expected, launcher):
    require(r["schema"] == "bolt.session-bench/1" and r["binary"] == expected
            and r["script"] == sha(SCRIPTS/"bench_session.py") and r["launcher"] == launcher
            and r["turns"] == 5000 and r["history_bytes"] == 72 + 48 * r["turns"]
            and len(r["append_command_ns"]) == r["turns"] and all(map(positive,r["append_command_ns"]))
            and r["setup_ns"] >= sum(r["append_command_ns"]) and r["rejected"] == CHECKPOINT_NEGATIVES
            and r["host"]["arch"] == "x86_64" and r["host"]["cpu"], "Wrong session run or controls")
    windows(r, "before", "after", "audit_before", "audit_after")
    quick = summary(r["samples"], FIELDS + ("prompt_ns",))
    full = summary(r["audit"], FIELDS)
    require(quick == r["summary"] and full == r["audit_summary"], "Incorrect recovery statistics")
    return dict(checkpoint_ns=quick["wall_ns"], prompt_ns=quick["prompt_ns"],
                checkpoint_maxrss_kib=quick["maxrss_kib"], replay_ns=full["wall_ns"],
                replay_maxrss_kib=full["maxrss_kib"])


def history(r, expected):
    require(r["schema"] == "bolt.history/1" and r["sessions"] == 10000 and r["page"] == 10
            and r["os"] == "Linux" and r["machine"] == "x86_64" and 1 <= r["workers"] <= 8
            and r["cycles"] == len(r["samples"]) == COUNT and positive(r["setup_ns"])
            and positive(r["bytes"]) and positive(r["warmup_ns"]["candidate"])
            and r["executables"] == {"candidate":{"version":"bh 5.0.0-alpha.7", "sha256":expected}}
            and all(r.get(k) is True for k in TASK_CONTROLS), "Wrong one-arm history run or controls")
    windows(r, "before", "after")
    require(all(positive(row["trial"]) and row["trial"] == i and row["arm"] == "candidate" and positive(row["wall_ns"])
                for i,row in enumerate(r["samples"], 1)), "Invalid task page sequence")
    dist = distribution(row["wall_ns"] for row in r["samples"])
    require(r["distribution_ns"] == {"candidate":dist}, "Incorrect history statistics")
    return dict(tasks_ns=dist)


def named(r, expected):
    require(r["schema"] == NAMED and r["binary"] == expected and r["drivers"] == drivers()
            and r["sessions"] == 10000 and r["page"] == 10 and r["cycles"] == COUNT
            and r["machine"] == "x86_64" and r["model"] and 1 <= r["workers"] <= 8
            and positive(r["setup_ns"]) and r["index_bytes"] == 120 * 10000
            and r["journal_bytes"] > r["index_bytes"], "Wrong named history run")
    windows(r, "before", "after")
    samples = r["samples"]
    for i,row in enumerate([r["warmup"], *samples]):
        require(set(row) == set(MEASURES) | ({"trial"} if i else set())
                and (not i or (positive(row["trial"]) and row["trial"] == i))
                and all(positive(row[k]) for k in MEASURES)
                and row["tasks_ns"] < row["named_ns"] < row["reopened_ns"],
                "Wrong cumulative history timings")
    result = summary([{k:row[k] for k in MEASURES} for row in samples], MEASURES)
    require(r["summary"] == result, "Incorrect named history statistics")
    return dict(named_store=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session",type=Path,help="bench_session.py with 5000 turns, 100 samples and 100 audits")
    parser.add_argument("--history",type=Path,help="bench_history.py without --control, 10000 tasks, 100 cycles")
    parser.add_argument("--named",type=Path,help="bench_named_history.py with 10000 sessions and 100 cycles")
    parser.add_argument("--binary",type=Path,help="Also verify this executable's identity without launching it")
    opts = parser.parse_args()
    expected = binary_id(LAB,None)
    if not (opts.history or opts.session or opts.named):
        opts.history = ARCHIVE / "history-tasks-a7.json"
        opts.named = ARCHIVE / "history-named-a7.json"
        opts.session = ARCHIVE / "history-session-a7.json"
    require(not opts.binary or expected == sha(opts.binary),
            "Supply data and match the Linux x86-64 checkpoint release")
    out = dict(binary=expected)
    if opts.session:
        out.update(session(load(opts.session), expected, sha(SCRIPTS/"measure_child.cpp")))
    if opts.history:
        out.update(history(load(opts.history), expected))
    if opts.named:
        out.update(named(load(opts.named), expected))
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()

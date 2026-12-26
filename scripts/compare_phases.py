#!/usr/bin/env python3
"""Replay launch, delivery and cleanup intervals from the matched CLI trials."""
import argparse
import json
from pathlib import Path

import bench_cli
import bench_edit_task
import bench_read_task
import compare_recorded
from compare import distribution, require


def elapsed(row, finish):
    end = row[finish]
    require(end > 0, "Missing result timestamp")
    # Reader wakeups can occur after wait4, even when bytes were written earlier.
    # Keep the signed gap so the tail is not biased toward long shutdowns.
    intervals = dict(first_request_ns=row["first_ns"], source_ns=row["evidence_ns"],
                     first_pct=100 * row["first_ns"] / end, delivered_ns=end,
                     after_source_ns=end - row["evidence_ns"], exit_ns=row["wall_ns"],
                     exit_minus_delivery_ns=row["wall_ns"] - end)
    if finish == "result_ns":
        intervals["artifact_ns"] = row["artifact_ns"]
        intervals["artifact_minus_delivery_ns"] = row["artifact_ns"] - end
    return intervals


def summarize(samples):
    controls = samples["bolt"]
    require(len(controls) > 0, "No measured trials")
    out = {}
    for arm, rows in samples.items():
        require(rows.keys() == controls.keys(), "Mismatched cycles")
        results = {k: distribution(s[k] for s in rows.values()) for k in rows[1]}
        results["delivered_after_exit"] = sum(s["exit_minus_delivery_ns"] < 0 for s in rows.values())
        if arm != "bolt":
            for key in ("source_ns", "delivered_ns", "artifact_ns"):
                if key in rows[1]:
                    diffs = [row[key] - controls[i][key] for i, row in rows.items()]
                    results["paired_" + key] = dict(peer_minus_bolt=distribution(diffs),
                                                   bolt_earlier=sum(d > 0 for d in diffs))
        out[arm] = results
    return out


def replay(path, driver, finish, commands):
    before = bench_cli.digest(path)
    header, _ = driver.audit(path)
    compare_recorded.same_tools(header, commands)
    rows = {arm: {} for arm in header["arms"]}
    with path.open("rb") as stream:
        next(stream)
        for _ in range((header["cycles"] + 1) * len(rows)):
            sample = json.loads(stream.readline(bench_cli.LIMIT + 1))
            cycle = sample["cycle"]
            if cycle:
                bucket = rows[sample["arm"]]
                require(cycle not in bucket, "Repeated cycle")
                bucket[cycle] = elapsed(sample, finish)
    require(before == bench_cli.digest(path), "Changed trial while reading")
    return dict(sha256=before, observations=summarize(rows))


def compare(release):
    compare_recorded.report(release)
    root = release.LAB / "cli"
    commands, _ = bench_cli.audit(root / "commands.jsonl")
    return dict(version=release.VERSION,
                read=replay(root / "read-task.jsonl", bench_read_task, "answer_ns", commands),
                edit=replay(root / "edit-task.jsonl", bench_edit_task, "result_ns", commands))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    study = parser.add_mutually_exclusive_group()
    for name in ("alpha7", "alpha8"):
        study.add_argument("--" + name, action="store_const", const=name, dest="study",
                           help=f"Use the {name} archive")
    options = parser.parse_args()
    try:
        report = compare(compare_recorded.cli_release(options.study))
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, StopIteration) as exc:
        parser.error(f"Incomplete CLI samples. {exc}")
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))

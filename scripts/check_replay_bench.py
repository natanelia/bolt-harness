#!/usr/bin/env python3
"""Check saved recovery, history and paired-export results without running Bolt."""
import argparse
import json
from pathlib import Path
import random
import re

from bench_patch import audit as patch_audit
from bench_port_session import valid
from bench_ports import MEASURES
from compare import distribution, require

ARMS = ("candidate", "control")
TASKS = ("read", "eight_edits")
HISTORY_CONTROLS = ("fresh_insert", "torn_withheld", "restored", "in_place_rerank", "tied_names", "removal")


def identity(path):
    head, row = map(json.loads, path.read_text().splitlines())
    ir = row["llvm_ir"]
    require(head["schema"] == "bolt.build/1" and head["checkpoint"] is True and
            re.fullmatch("[0-9a-f]{40}", head["revision"]) and row["exit"] == 0 and
            row["target"] == ir["triple"] == "x86_64-unknown-linux-musl" and
            row["bytes"] > 0 and ir["modules"] > 0 and ir["controller_bytes"] > 0 and
            all(re.fullmatch("[0-9a-f]{64}", k) for k in (row["sha256"], ir["controller_sha256"])),
            "Incomplete release capture")
    return dict(revision=head["revision"], bytes=row["bytes"], sha256=row["sha256"])


def recovery(report, builds, n):
    require(report["schema"] == "bolt.journal-bench/1" and report["seed"] == 205177 and
            report["pairs"] == n and report["binaries"] == builds and
            set(report["fixtures"]) == set(TASKS) and len(report["samples"]) == 4*n,
            "Inconsistent journal trial")
    rng = random.Random(205177)
    records = iter(report["samples"])
    summary = {}
    for name, frames in zip(TASKS, (3, 11)):
        fixture = report["fixtures"][name]
        require(fixture["negative_controls"] == 5 and fixture["frames"] == frames and
                re.fullmatch("[0-9a-f]{64}", fixture["sha256"]) and
                0 < fixture["max_body"] < fixture["bytes"] and
                (fixture["bytes"] > 2*1024*1024) == (name == "eight_edits"),
                "Missing controls or unexpected journal shape")
        leads = list(ARMS) * (n // 2) + list(ARMS[:n % 2])
        rng.shuffle(leads)
        results = {arm: [] for arm in ARMS}
        for pair, first in enumerate(leads):
            for position, arm in enumerate(ARMS if first == ARMS[0] else ARMS[::-1]):
                row = next(records)
                require((row["case"], row["pair"], row["position"], row["arm"]) ==
                        (name, pair, position, arm) and valid({key: row.get(key) for key in MEASURES}),
                        "Incomplete, repeated or reordered recovery")
                results[arm].append(row)
        summary[name] = {arm: {k: distribution(r[k] for r in rows) for k in MEASURES}
                         for arm, rows in results.items()}
    require(summary == report["summary"], "Incorrect recovery statistics")
    return summary


def history(report, builds, n):
    require(report["schema"] == "bolt.history/1" and report["cycles"] == n and
            report["sessions"] == 10000 and report["page"] == 10 and
            len(report["samples"]) == 2*n and
            all(report.get(k) is True for k in HISTORY_CONTROLS) and
            {k: v["sha256"] for k, v in report["executables"].items()} == builds,
            "Missing history controls or changed build")
    rng = random.Random(81053)
    records = iter(report["samples"])
    results = {arm: [] for arm in ARMS}
    for trial in range(1, n+1):
        order = list(ARMS)
        rng.shuffle(order)
        for arm in order:
            row = next(records)
            require(row["arm"] == arm and row["trial"] == trial and
                    type(row["wall_ns"]) is int and row["wall_ns"] > 0,
                    "Incomplete, repeated or reordered history page")
            results[arm].append(row["wall_ns"])
    summary = {arm: distribution(times) for arm, times in results.items()}
    require(report["distribution_ns"] == summary, "Incorrect page statistics")
    return summary


def audit(control, candidate, journal_path, history_path, patch_path):
    builds = dict(control=identity(control), candidate=identity(candidate))
    ids = {k: build["sha256"] for k, build in builds.items()}
    require(len(set(ids.values())) == 2, "Expected different builds")
    replay = recovery(json.loads(journal_path.read_text()), ids, 100)
    pages = history(json.loads(history_path.read_text()), ids, 100)
    head, _ = patch_audit(patch_path)
    require(head["samples"] == 100 and all(
        all(head["tools"][key].get(field) == v for field, v in builds[arm].items())
        for key, arm in (("control", "control"), ("trial", "candidate"))), "Unrelated export trial")
    for name, rows in [*replay.items(), ("page", {k: {"wall_ns": v} for k, v in pages.items()})]:
        for arm in ("control", "candidate"):
            stats = rows[arm]
            ns = stats["wall_ns"]
            rss = stats.get("maxrss_kib", {}).get("p50")
            print(name, builds[arm]["revision"][:7], f'{ns["p50"]/1e6:.3f} / {ns["p95"]/1e6:.3f} ms',
                  "" if rss is None else f"{rss} KiB")
    print("Paired recovery and history checks passed. All six export shapes match the same builds.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("control", "candidate", "journal", "history", "patch"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    audit(args.control, args.candidate, args.journal, args.history, args.patch)

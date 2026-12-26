#!/usr/bin/env python3
"""Replay five consecutive twenty-pair alpha.8 lane captures. Never runs Bolt."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report as replay
from report import ARMS, digest, need, positive, stats

BLOCKS = 5
PAIRS = 20
# Frozen fixture file digests and modes plus the three scripted actions.
INPUTS = "d1916c18d315fbd2f1c2cb1525741458ff72c8451abe29a077933c3e1e11aad9"
STREAMS = {"run", "explain", "recover"}
ORDER_METRICS = ("wall_us", "initial_create_us", "repeated_create_us", "management_us",
                 "attach_us", "eligible_us", "qemu_cpu_us")
COSTS = ("wall_us", "guest_starts", "controller_span_cpu_us", "qemu_cpu_us", "create_us",
         "initial_create_us", "repeated_create_us", "management_us", "attach_us",
         "restart_check_us", "cleanup_us", "rejected_us")


def counter(data, name):
    entries = [line.split() for line in data.splitlines()]
    value, = [v for k,v in entries if k == name]
    return positive(int(value), True)


def boundary(sample):
    # A clock step, quota change or counter reset makes the cross-block comparison uncertain.
    return (positive(sample["time_ns"]), counter(sample["cpu"], "usage_usec"),
            counter(sample["cpu"], "throttled_usec"), counter(sample["memory_events"], "oom"),
            counter(sample["memory_events"], "oom_kill"))


def details(path, row, previous, memory_limit, seen):
    need(path.is_dir() and not path.is_symlink(), "unexpected arm directory")
    inventory = {p.name for p in path.iterdir()}
    required = {name+".jsonl" for name in STREAMS}
    allowed = required | {name+".stderr" for name in STREAMS} | {"state"}
    need(required <= inventory <= allowed, "unexpected arm files")
    before, after = boundary(row["start"]), boundary(row["finish"])
    need(all(x <= y <= z for x,y,z in zip(previous, before, after, strict=True))
         and row["start"]["memory_limit"] == row["finish"]["memory_limit"] == memory_limit,
         "overlap, changed memory limit or host counters moved backward")
    # Both calls below operate on the streams authenticated by this row.
    trial = replay.trial(path, "lanes", row["arm"], row, seen)["fix"]
    hashes = replay.lane_hashes(row["streams"])
    receipt = replay.events(path, "run", hashes)[-1]["receipt"]
    need(before[0]//1_000_000 <= positive(receipt["started_ms"]) <= after[0]//1_000_000
         and all(str(receipt["memory"][mark]["cgroup_v2"]["limit_bytes"]) == memory_limit
                 for mark in ("host_start", "host_finish")), "task outside capture or host limit drift")
    spans = [e["data"] for e in replay.events(path, "explain", hashes) if e.get("operation") == "timing"]
    opening = sum(replay.duration(s) for s in spans if s["operation"] == "launcher_open")
    # Cleanup already includes final launcher retirement. Do not add that span again.
    management = opening + trial["engine_check_us"] + trial["restart_check_us"] + trial["cleanup_us"]
    trial.update(launcher_open_us=opening, management_us=management,
                 repeated_create_and_management_us=trial["repeated_create_us"] + management,
                 controller_span_cpu_us=sum(positive(s["controller_cpu_us"], True) for s in spans),
                 ambient_throttled_us=after[2]-before[2])
    need(sum(trial[k] for k in replay.SPLIT) == trial["wall_us"] and opening <= trial["guest_other_us"],
         "incomplete wall partition")
    return trial, after


def summary(pairs, keys):
    result = {}
    for key in keys:
        ordinary = [pair[ARMS[0]][key] for pair in pairs]
        retained = [pair[ARMS[1]][key] for pair in pairs]
        delta = [a-b for a,b in zip(ordinary,retained,strict=True)]
        result[key] = {ARMS[0]:stats(ordinary), ARMS[1]:stats(retained),
                       "per_check_minus_per_task":stats(delta)}
        if key in ("wall_us", "eligible_us", "initial_create_us", "qemu_cpu_us"):
            result[key]["task_over_check"] = stats([b/a for a,b in zip(ordinary,retained,strict=True)])
        if key == "wall_us":
            result[key].update(faster=sum(v > 0 for v in delta), tied=delta.count(0),
                               slower=sum(v < 0 for v in delta))
    return dict(pairs=len(pairs), metrics=result)


def series(roots):
    """Accept complete captures in collection order. Never remove or replace observations."""
    need(len(roots) == BLOCKS and all(p.is_dir() and not p.is_symlink() for p in roots)
         and len({p.resolve(strict=True) for p in roots}) == BLOCKS, "use distinct complete block directories")
    observed, captures, blocks, pairs = set(), set(), [], []
    previous = (0,0,0,0,0)
    reference = memory_limit = first = None
    for root in roots:
        header, *rows = replay.records(root/"results.jsonl")
        need(header["schema"] == "bolt.lanes.launcher/1" and header["pairs"] == PAIRS
             and len(rows) == 2*PAIRS+1 and rows[-1] == dict(complete=True, samples=2*PAIRS)
             and digest([header["fixture"],header["script_sha256"]]) == INPUTS,
             "unexpected lane block, inputs or pair count")
        capture = digest([header,*rows])
        need(capture not in captures, "replayed block")
        captures.add(capture)
        if reference is None:
            reference = header
            memory_limit = rows[0]["start"]["memory_limit"]
            first = boundary(rows[0]["start"])
            need(header["machine"] == "x86_64" and header["kernel"] and header["cpu"]
                 and header["affinity"] and header["affinity"] == sorted(set(header["affinity"]))
                 and all(type(n) is int and n >= 0 for n in header["affinity"])
                 and re.fullmatch(r"[1-9]\d* [1-9]\d*",header["quota"])
                 and re.fullmatch(r"[1-9]\d*",memory_limit), "incomplete host profile")
        need(digest(header) == digest(reference), "host profile, fixture or driver drift")
        # Keep all single-study gates. The second read binds each stream to this manifest
        # and uses one global set across block boundaries for tasks and all effects.
        need(replay.report(root)["comparable"], "single-block replay failed")
        sample = []
        for cycle in range(PAIRS):
            pair = {}
            for index in range(2):
                row = rows[2*cycle+index]
                arm = ARMS[(cycle+index)%2]
                need((row["arm"],row["cycle"]) == (arm,cycle), "order drift")
                pair[arm], previous = details(root/f"{cycle}-{arm}", row, previous, memory_limit, observed)
            sample.append(pair)
        pairs.extend(sample)
        need(digest(replay.records(root/"results.jsonl")) == capture, "manifest changed during replay")
        blocks.append(dict(manifest=capture, start_ns=rows[0]["start"]["time_ns"], finish_ns=previous[0],
                           **summary(sample, ("wall_us", "initial_create_us"))))
    # One task plus three guest intents in both arms, one lease in the retained arm.
    need(len(observed) == 9*BLOCKS*PAIRS, "inconsistent task or effect inventory")
    totals = {arm:{name:sum(p[arm][name] for p in pairs) for name in COSTS} for arm in ARMS}
    host = {k:reference[k] for k in ("machine","kernel","cpu","affinity","quota")}
    host.update(memory_limit_bytes=int(memory_limit), physical_identity_attested=False,
                ambient_oom_events=previous[3]-first[3], ambient_oom_kills=previous[4]-first[4])
    return dict(schema="bolt.lanes.series/1", binary=reference["binary"], host=host, blocks=blocks,
                aggregate=summary(pairs, sorted(pairs[0][ARMS[0]])),
                first_arm={arm:summary(pairs[i::2],ORDER_METRICS) for i,arm in enumerate(ARMS)},
                totals=totals, tasks=len(pairs)*2, guest_starts=len(pairs)*6, leases=len(pairs),
                failed_arms=0, rejected_candidates=len(pairs)*2, external_inference_calls=0,
                human_review_ms=None, operation_cost_usd=None, default_change=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs=BLOCKS, help="Twenty pairs in each block, in capture order")
    try:
        result = series(parser.parse_args().directory)
    except replay.ERRORS as error:
        reason = str(error) if isinstance(error, replay.Invalid) else type(error).__name__
        parser.exit(1, "Series withheld. "+reason+"\n")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))

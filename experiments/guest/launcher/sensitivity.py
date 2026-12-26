#!/usr/bin/env python3
"""Describe order and timing sensitivity after the complete lanes replay. No Bolt runs."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import series
from report import ARMS, ERRORS, Invalid, digest, events, lane_hashes, need, records, stats


def measurements(root, manifest):
    # Reuse the verified order and digests. Re-read only the values needed here.
    source = records(root / "results.jsonl")
    need(digest(source) == manifest, "block changed after replay")
    pairs = []
    for row in source[1:-1]:
        if len(pairs) == row["cycle"]:
            pairs.append({})
        arm = row["arm"]
        path = root / f"{row['cycle']}-{arm}"
        need(path.is_dir() and not path.is_symlink(), "missing or linked trial")
        trace = events(path, "explain", lane_hashes(row["streams"]))
        baseline, = [e["data"] for e in trace if e.get("operation") == "timing"
                     and e["data"]["operation"] == "baseline"]
        pairs[-1][arm] = (row["wall_us"], row["receipt_us"], baseline["metrics"]["guest"]["create_us"])
    return [[tuple(pair[arm][i] for arm in ARMS) for i in range(3)] for pair in pairs]


def describe(blocks):
    pairs = [pair for block in blocks for pair in block]
    # Each quartet includes check then task followed by task then check.
    quartets = [(a + c, b + d) for block in blocks
                for ((a, b), _, _), ((c, d), _, _) in zip(block[::2], block[1::2], strict=True)]
    first_slower_or_equal = [(a, b) for (a, b), _, (m, n) in pairs if n >= m]
    return dict(
        paired_wall=stats([b / a for (a, b), _, _ in pairs]),
        paired_receipt=stats([d / c for _, (c, d), _ in pairs]),
        balanced_quartets=dict(count=len(quartets), faster=sum(d < c for c, d in quartets),
                               task_over_check=stats([d / c for c, d in quartets])),
        task_first_create_no_faster=dict(count=len(first_slower_or_equal),
                                         faster_through_exit=sum(b < a for a, b in first_slower_or_equal)),
        omit_one_block_wall_p50=[
            stats([b / a for j, block in enumerate(blocks) if i != j for (a, b), _, _ in block])["p50"]
            for i in range(len(blocks))])


def totals(rows):
    ordinary, retained = [rows[arm] for arm in ARMS]
    keys = ("initial_create_us", "repeated_create_us", "management_us", "attach_us")
    delta = {k: ordinary[k] - retained[k] for k in keys}
    # Remainder contains packing, unassigned guest work, non-guest and outside-receipt time.
    # Management already contains retirement. VM execution is included in attachment.
    wall = ordinary["wall_us"] - retained["wall_us"]
    delta["remainder_us"] = wall - sum(delta.values())
    return dict(task_over_check=retained["wall_us"] / ordinary["wall_us"],
                check_minus_task_us=wall, components=delta)


def replay(roots):
    audited = series.series(roots)
    blocks = [measurements(path, block["manifest"])
              for path, block in zip(roots, audited["blocks"], strict=True)]
    result = describe(blocks)
    need(result["paired_wall"] == audited["aggregate"]["metrics"]["wall_us"]["task_over_check"],
         "paired ratios changed after replay")
    return dict(schema="bolt.lanes.sensitivity/1", series_digest=digest(audited),
                interpretation="One scripted fixture. Descriptive only. No confidence or promotion claim.",
                **result, totals=totals(audited["totals"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs=series.BLOCKS)
    try:
        report = replay(parser.parse_args().directory)
    except ERRORS as error:
        reason = str(error) if isinstance(error, Invalid) else type(error).__name__
        parser.exit(1, "Sensitivity withheld. " + reason + "\n")
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))

#!/usr/bin/env python3
"""Median within-run shares. Pass totals exclude startup and output."""
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profile_scan import audit, KEYS

GROUPS = {
    "file": ("open", "read", "end", "close"),
    "match": ("matches",),
    "screen_and_match": ("screen", "matches"),
    "list": ("list",),
    "open": ("open",),
}


def shares(path):
    result = audit(path)
    head, *samples, tail = map(json.loads, path.read_bytes().splitlines())
    for case, item in result.items():
        timed = [r for r in samples if r["case"] == case and r["trial"] and r["arm"] == "timed"]

        def percentage(names):
            indexes = [KEYS.index(k) for k in names]
            values = [sum(p[2][i] for p in r["phases"] for i in indexes) /
                      sum(p[1] for p in r["phases"]) for r in timed]
            return round(100 * median(values), 2)

        item["shares_pct"] = {label: percentage(names) for label, names in GROUPS.items()}

    def throttled(counts):
        return int(dict(line.split() for line in counts["cpu"].splitlines())["nr_throttled"])

    return dict(throttled_periods=throttled(tail["end"])-throttled(head["start"]), cases=result)


if __name__ == "__main__":
    print(json.dumps(shares(Path(sys.argv[1])), indent=2, sort_keys=True))

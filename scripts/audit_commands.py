#!/usr/bin/env python3
"""Recompute every command summary, including order and warm-up exclusions, without rerunning Bolt."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import re

from bench_commands import BODY, CASES, SEED
from compare import distribution, require

ARMS = ("control", "trial")
COUNTERS = {"cpu_us", "forced_switches", "maxrss_kib", "minor_faults", "voluntary_switches", "wall_ns"}


def digest(value):
    return bool(re.fullmatch(r"[a-f0-9]{64}", value))


def expected(cycles):
    rng = random.Random(SEED)
    orders = {k: [n % 2 for n in range(cycles)] for k in CASES}
    for order in orders.values():
        rng.shuffle(order)
    for cycle in range(cycles + 1):
        for case in rng.sample(list(CASES), len(CASES)):
            reverse = cycle and orders[case][cycle-1]
            for arm in (ARMS[::-1] if reverse else ARMS):
                yield cycle, case, arm


def audit(path):
    def take(source):
        line = source.readline(64 * 1024)
        require(line.endswith(b"\n"), "Missing or unbounded measurement")
        return json.loads(line)

    with path.open("rb") as stream:
        head = take(stream)
        cycles = head["cycles"]
        copies = head.get("copies", 0)
        require(head["schema"] == ("bolt.command-cost/2" if copies else "bolt.command-cost/1")
                and type(copies) is int and 0 <= copies <= min(cycles, 10) and head["seed"] == SEED
                and head["cases"] == CASES and type(cycles) is int and 1 <= cycles <= 1000
                and head["source"] == hashlib.sha256(BODY.encode()).hexdigest()
                and set(head["binaries"]) == set(ARMS)
                and all(digest(x) for x in (head["launcher"], head["measure"], *head["binaries"].values()))
                and len(head["help"]) >= 26 and {"chat", "tui", "list", "login status"} <= set(head["help"])
                and all(digest(x) for x in head["help"].values()), "Changed command protocol, fixture or help inventory")
        groups = {case: {arm: [] for arm in ARMS} for case in CASES}
        for cycle, case, arm in expected(cycles):
            row = take(stream)
            require((row.pop("cycle"), row.pop("case"), row.pop("arm")) == (cycle, case, arm),
                    "Missing or reordered command")
            if copies:
                require(row.pop("copy", None) == cycle % copies, "Missing or reordered executable copy")
            fields = COUNTERS if case == "version" else COUNTERS | {"controller_us"}
            require(row.keys() == fields and all(type(x) is int and x >= 0 for x in row.values())
                    and row["maxrss_kib"] and row["wall_ns"] and row.get("controller_us", 0)*1000 <= row["wall_ns"],
                    "Invalid command counters")
            if cycle:
                groups[case][arm].append(row)
        end = take(stream)
        require(not stream.read(1) and head["start"]["time_ns"] < end["end"]["time_ns"], "Unexpected command trailer")
        proof = end["evidence"]
        require(proof["version"].startswith("bh ") and proof["read"] == proof["search"]
                and digest(proof["read"]) and digest(proof["ask"]), "Missing command evidence")
        summary = {case: {arm: {key: distribution(row[key] for row in rows) for key in rows[0]}
                          for arm, rows in arms.items()} for case, arms in groups.items()}
        require(summary == end["summary"], "Command summary differs from its inputs")
        return head, proof, summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("files", type=Path, nargs="+")
    for path in cli.parse_args().files:
        head, proof, results = audit(path)
        print(path.name, head["cycles"], "pairs per command", proof["version"])
        for case, groups in results.items():
            print(case, "median wall µs, CPU µs, peak RSS KiB",
                  {arm: (row["wall_ns"]["p50"]//1000, row["cpu_us"]["p50"], row["maxrss_kib"]["p50"])
                   for arm, row in groups.items()})

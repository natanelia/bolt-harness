#!/usr/bin/env python3
"""Paired synthetic QEMU launch costs. Never enables reuse for normal users."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import time

from check_groups import case


def guards(left, right):
    for key in ("language", "wrong", "rechecked", "stale_blocked", "scratch_witness"):
        assert left[key] == right[key]
    for key in ("base", "candidate", "provider", "patch_digest", "checker", "status",
                "contract", "before", "after", "host_changes", "usage"):
        assert left["receipt"][key] == right["receipt"][key], key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--cycles", type=int, choices=range(1, 11), default=1)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    trials = [(lang, wrong) for lang in ("python", "javascript") for wrong in (False, True)]
    seed = 135603
    rng = random.Random(seed)
    summary = []
    with args.out.open("x") as f:
        def record(row):
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
            f.flush()
            os.fsync(f.fileno())
        record(dict(schema="bolt.launchers/1", seed=seed, cycles=args.cycles,
                    binary=hashlib.sha256(binary.read_bytes()).hexdigest(), os=platform.system(),
                    machine=platform.machine(), kernel=platform.release(),
                    conditions="Sequential, interleaved. Uncontrolled OS cache. Independent VM per test file. Synthetic inputs."))
        for cycle in range(args.cycles):
            rng.shuffle(trials)
            for i, (language, wrong) in enumerate(trials):
                arms = ["per_test", "per_group"]
                if (cycle+i) % 2:
                    arms.reverse()
                pair = {}
                for arm in arms:
                    extra = ["--group-launcher"] if arm == "per_group" else []
                    start = time.time_ns()
                    try:
                        row = case(binary, language, wrong, extra, scratch_witness=True)
                    except Exception as exc:
                        record(dict(cycle=cycle, language=language, wrong=wrong,
                                    arm=arm, started_ns=start, error=type(exc).__name__))
                        raise
                    pair[arm] = row
                    record(dict(cycle=cycle, language=language, wrong=wrong, arm=arm,
                                started_ns=start, result=row))
                    print(cycle, language, "wrong" if wrong else "correct", arm,
                          row["receipt"]["status"], round(row["wall_us"]/1e6, 3), "s", flush=True)
                guards(pair["per_group"], pair["per_test"])
                summary.append(pair["per_group"]["wall_us"]/pair["per_test"]["wall_us"])
    print(len(summary), "matched pairs. Median observed wall ratio", round(statistics.median(summary), 4))
    print("Diagnostic only. No claim about live providers, human review, tail latency or a release default.")


if __name__ == "__main__":
    main()

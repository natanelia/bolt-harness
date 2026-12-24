"""Time two Java compiler tiers under the same specification and TLC coverage checks."""
import argparse
import json
from pathlib import Path
import random
import statistics
import time

import check


def measure(jar, model, pairs):
    _, command, version = list(check.engines(jar))[-1]
    variants = {"baseline": command, "tier1": [command[0], "-XX:TieredStopAtLevel=1", *command[1:]]}
    text, cfg = [(check.HERE / (model + ext)).read_text() for ext in (".tla", ".cfg")]
    order = random.Random(52136)
    raw = []
    for i in range(pairs + 1):
        for variant in order.sample(list(variants), len(variants)):
            start = time.perf_counter_ns()
            states = check.run(variants[variant], model, text, cfg)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            check.require(states == check.COVERAGE[model], f"Unexpected coverage {states}")
            raw.append(dict(trial=i, variant=variant, wall_ms=elapsed, states=states))
        print(f"{i} of {pairs} pairs", flush=True)
    for variant in variants:
        median = statistics.median(r["wall_ms"] for r in raw if r["trial"] and r["variant"] == variant)
        print(f"{variant} median {median:.3f} ms")
    return dict(model=model, tlc=version, trials=raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    parser.add_argument("--model", choices=check.COVERAGE, default="ScanBinding")
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.pairs <= 1000:
        parser.error("Choose 1 to 1,000 pairs.")
    if args.out.exists():
        parser.error("Choose a new output path.")
    result = measure(args.jar, args.model, args.pairs)
    with args.out.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()

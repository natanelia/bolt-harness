#!/usr/bin/env python3
"""Run the bounded offline guest probe on the packaged witness and replay its receipt."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check_lanes import FIXTURE, expectations, inspect_outcome
from compare import require, sha, terminal, tree


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    before = tree(FIXTURE)
    expectations()
    with tempfile.TemporaryDirectory(prefix="nymcode-probe-") as temp:
        root = Path(temp)
        base = [binary, "--state", root / "history", "--json"]
        task = subprocess.run([*base, "doctor", "--live", "--probe-guest", FIXTURE],
                              cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=155)
        events = terminal(task.stdout)
        require(task.returncode == 0, str(events[-1].get("receipt", {}).get("reasons", task.returncode)))
        receipt = inspect_outcome(events, "probe")
        require(receipt["intent"] == "probe" and receipt["provider"] == "none" and
                receipt["probe"] == dict(route="guest", fixture="lanes", guest_verified=True,
                                         entitlement="unknown", inference=False), "Unexpected probe")
        replay = subprocess.run([*base, "review", receipt["task"]], cwd=root, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=30, check=True)
        require(terminal(replay.stdout, receipt["task"])[-1]["receipt"] == receipt, "Replay disagrees")
        require(tree(FIXTURE) == before, "Source changed")
        keep = ("status", "checker", "contract", "base", "candidate", "patch_digest", "probe",
                "before", "after", "usage", "host_changes", "unresolved_effects", "runner",
                "elapsed_us", "first_eligible_us")
        with args.out.open("x") as f:
            json.dump(dict(schema="bolt.guest-probe/1", sha256=sha(binary),
                           replayed=True, **{k: receipt[k] for k in keep}), f, indent=2)
            f.write("\n")
        print("Checked and replayed the bundled lanes witness.", flush=True)


if __name__ == "__main__":
    main()

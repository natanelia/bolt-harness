"""Verify a complete paired model report offline. Does not launch either checker."""
import argparse
import hashlib
import json
from pathlib import Path

import check

DEFAULT = check.HERE.parent / "evidence/alpha7/formal.json"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def controls(observed, rules):
    require(observed.keys() == rules.keys(), "Changed counterexample or witness inventory")
    for label, invariant in rules.items():
        case = observed[label]
        require(case.keys() == {"steps", "violated"} and case["violated"] == invariant
                and type(case["steps"]) is int and case["steps"] > 0,
                f"Missing expected invariant or trace for {label}")


def audit(data):
    require(data.keys() == {"tla-ts", "tlc"}, "Both model checkers are required")
    ts, tlc = data["tla-ts"], data["tlc"]
    require(ts["version"] == "0.0.24" and tlc["version"] == "1.8.0", "Unexpected checker version")
    for field in ("models", "replay"):
        require(json.dumps(ts[field], sort_keys=True) == json.dumps(tlc[field], sort_keys=True),
                f"Model checkers disagree on {field}")
    models = ts["models"]
    require(models.keys() == check.COVERAGE.keys() == check.MUTANTS.keys() == check.WITNESSES.keys(),
            "Incomplete model set")
    for name, row in models.items():
        spec = check.HERE / (name + ".tla")
        counts = tuple(row[key] for key in ("generated", "states", "depth"))
        require(row["model"] == check.sha(spec) and row["config"] == check.sha(spec.with_suffix(".cfg"))
                and all(type(n) is int for n in counts) and counts == check.COVERAGE[name],
                f"Model, configuration or coverage changed for {name}")
        controls(row["counterexamples"], {k: site[2] for k, site in check.MUTANTS[name].items()})
        controls(row["witnesses"], {k: "Unreachable"+k for k in check.WITNESSES[name]})
    replay = ts["replay"]
    require(replay["files"] == list(check.SAMPLES)
            and replay["projection"] == hashlib.sha256(check.recorded().encode()).hexdigest()
            and (replay["generated"], replay["states"], replay["depth"]) == (271, 234, 26),
            "Recorded trace set or projection changed")
    controls({k: replay[k] for k in ("duplicate_baseline", "false_verdict")},
             {"duplicate_baseline": "ValidStep", "false_verdict": "MatchesRun"})
    return dict(models=len(models), states=sum(row["states"] for row in models.values()),
                mutations=sum(len(row["counterexamples"]) for row in models.values()),
                witnesses=sum(len(row["witnesses"]) for row in models.values()),
                replay_files=len(replay["files"]), replay_states=replay["states"])


def unique(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs), "Duplicate field in model report")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, default=DEFAULT)
    report = parser.parse_args().report
    print(json.dumps(audit(json.loads(report.read_bytes(), object_pairs_hook=unique)), indent=2))

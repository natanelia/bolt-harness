#!/usr/bin/env python3
"""Exhaust the protocol model, then look for specific bad and reachable outcomes."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
FORMAL = HERE.parents[3] / "formal"
sys.path.insert(0, str(FORMAL))
from check import engines, run

MODEL = HERE / "ReaderLanes.tla"
CONFIG = MODEL.with_suffix(".cfg")
CAPTURE = MODEL.with_suffix(".report.json")
MUTATIONS = {
    "skip_earlier": (r"/\ s.committed \in s.success", r"/\ s.success # {}", "Sorted"),
    "starve_writer": ("s.issued < s.committed + 2 * Width\n    /\\ s' =",
                      "s.issued < s.committed + 4 * Width\n    /\\ s' =", "Buffered"),
    "read_after_gap": (r"Active /\ s.gap = Count /\ s.issued", r"Active /\ s.issued", "Authority"),
    "reuse_failed_lane": (r"(s.issued - Width) \in s.success",
                          r"(s.issued - Width) \in Completed", "Lane"),
    "writer_ahead": ("(~Own(s.issued) \\/ s.committed = s.issued)", "TRUE", "Writer"),
    "hide_early_error": ('THEN "error"', 'THEN "fallback"', "Outcome"),
}
PROBES = {
    "SharedTail": r's.plan = "shared" /\ s.result = "complete"',
    "FallbackAfterWrap": r's.plan = "three" /\ s.result = "fallback" /\ s.gap = 7',
    "FirstFailure": r's.plan = "four" /\ s.result = "error" /\ s.committed = 1 /\ s.faults = {1,2}',
    "FullWindow": r's.issued = 8 /\ s.committed = 0',
    "CancelDrain": r's.result = "cancelled" /\ Busy # {} /\ s.committed > 0',
}
GRAPH = (28939, 8686, 29)


def variants():
    code, cfg = MODEL.read_text(), CONFIG.read_text()
    for key, (old, new, rule) in MUTATIONS.items():
        if code.count(old) != 1 or rule not in cfg.split():
            raise ValueError("Changed mutation site " + key)
        yield key, code.replace(old, new), cfg, rule
    for key, expr in PROBES.items():
        rule = "Not" + key
        model = code[:code.rindex("\n===")] + "\n" + rule + " == ~(" + expr + ")\n====\n"
        yield key, model, cfg + "\nINVARIANT " + rule + "\n", rule


def check(jar):
    files = (MODEL, CONFIG, Path(__file__), FORMAL / "check.py")
    result = dict(files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}, engines={})
    tests = list(variants())
    for key, command, version in engines(jar):
        graph = run(command, MODEL.stem, MODEL.read_text(), CONFIG.read_text())
        if graph != GRAPH:
            raise ValueError(f"{key} checked a different graph {graph}")
        issues = {}
        for name, model, cfg, expected in tests:
            issues[name] = run(command, MODEL.stem, model, cfg, expected)
        result["engines"][key] = dict(version=version, generated=graph[0], distinct=graph[1],
                                      depth=graph[2], traces=issues)
        print(key, graph, len(issues), "negative and reachability checks", flush=True)
    if result["engines"]["tlc"]["traces"] != result["engines"]["tla-ts"]["traces"]:
        raise ValueError("Checker disagreement")
    return (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, required=True)
    parser.add_argument("--record", type=Path, help="Write a new file instead of comparing with the checked report")
    args = parser.parse_args()
    raw = check(args.tlc_jar)
    if args.record:
        with args.record.open("xb") as out:
            out.write(raw)
    elif raw != CAPTURE.read_bytes():
        raise SystemExit("Changed graph, version, trace, or input")

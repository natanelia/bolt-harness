#!/usr/bin/env python3
"""Run the same terminal observations on the controller that moved its local comparison."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import conform
import runtime
from conform import check, verify

REVISION = "4f7eaf1c73e23bf7042007b18a983ab5791e2b6b"
OUT = HERE/"moved.json"
VARIANT = "moved_guard"


def project():
    hashes = conform.graph()["inputs"]
    hashes["moved.py"] = check.sha(Path(__file__))
    for path in ("src/agent.rs", "src/agent/sandbox.rs", "scripts/check_sandbox_sync.py"):
        body = subprocess.check_output(["git", "show", f"{REVISION}:{path}"], cwd=verify.ROOT,
                                       timeout=5, env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
        hashes[path] = hashlib.sha256(body).hexdigest()
    return hashes


def collect(binary):
    runtime.case.HERE = runtime.HERE
    measured = runtime.case.run(binary, False, check=runtime.verify)
    previous = json.loads(conform.CAPTURE.read_text())
    observed = dict(measured, inputs=previous["inputs"])
    if {**previous, "binary":measured["binary"], "kernel":measured["kernel"]} != observed:
        raise ValueError("The new observation differs from the baseline")
    return observed


def witness(jar):
    samples, wrong = conform.cases()
    name, source, _, _ = next(verify.variants(VARIANT))
    if name != "graph":
        raise ValueError("Expected the full model")
    engines = {}
    for engine, command, version in verify.bounded_engines(jar):
        found = {}
        for label, (case, row) in {**{key:(key, row) for key, row in samples.items()}, **wrong}.items():
            pred = conform.condition(case, row)
            spec = source[:source.rindex("\n===")] + f"\nNoMatch == ~({pred})\n====\n"
            cfg = "SPECIFICATION Spec\nINVARIANT NoMatch\n"
            if label in wrong:
                size = check.run(command, verify.MODEL.stem, spec, cfg)
                if size != verify.GRAPHS[VARIANT]:
                    raise ValueError("Negative control failed")
                found[label] = "unreachable"
            else:
                found[label] = check.run(command, verify.MODEL.stem, spec, cfg, "NoMatch")["steps"]
        engines[engine] = found
        print(engine, version, len(samples), "matches and", len(wrong), "rejected controls", flush=True)
    if engines["tlc"] != engines["tla-ts"]:
        raise ValueError("Checkers disagree")
    return engines


def check_record(data):
    samples, wrong = conform.cases()
    if data["revision"] != REVISION or data["variant"] != VARIANT or data["inputs"] != project():
        raise ValueError("Review changed inputs")
    results = data["results"]
    if set(results) != {"tlc", "tla-ts"} or results["tlc"] != results["tla-ts"]:
        raise ValueError("Missing engine")
    if (set(results["tlc"]) != set(samples) | set(wrong) or
            any(results["tlc"][k] != "unreachable" for k in wrong) or
            any(results["tlc"][k] not in range(2, 17) for k in samples)):
        raise ValueError("Incomplete traces")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--tlc-jar", type=Path)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    if args.record and not (args.tlc_jar and args.binary):
        parser.error("Record a complete run with both the new binary and both checkers")
    data = dict(inputs=project(), revision=REVISION, variant=VARIANT)
    if not args.record:
        reference = json.loads(OUT.read_text())
        check_record(reference)
    if args.binary:
        report = collect(args.binary.resolve(strict=True))
        print(len(report["traces"]), "receipts match original traces, binary", report["binary"], flush=True)
        data.update(binary=report["binary"], kernel=report["kernel"])
    if args.tlc_jar:
        data["results"] = witness(args.tlc_jar)
        if not args.record and data["results"] != reference["results"]:
            raise ValueError("Replay changed")
    if args.record:
        check_record(data)
        with args.record.open("x") as target:
            json.dump(data, target, sort_keys=True, indent=2)
            target.write("\n")
    else:
        print("Archive and requested checks passed")


if __name__ == "__main__":
    main()

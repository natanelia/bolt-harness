#!/usr/bin/env python3
"""Replay observable active-draft traces as existential checks against the shipped cut."""
import argparse
import json
from pathlib import Path
import resource
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify

check = verify.check
CAPTURE = HERE / "runtime.report.json"
REPORT = HERE / "conformance.json"
PLANS = {"pair", "ask", "alias", "wide", "aliasWide", "invalid", "range", "missing"}
INTERRUPTS = {"shrink", "renew", "revoke", "stop", "editA", "editB", "editC"}


def cases():
    runtime = json.loads(CAPTURE.read_text())
    if check.sha(HERE / "runtime.py") != runtime["driver"] or runtime["inference"] or runtime["host_changes"]:
        raise ValueError("Runtime capture changed")
    for name, digest in runtime["inputs"].items():
        if name not in {"scripts/check_conversation.py", "scripts/check_statusline.py", "scripts/check_sandbox.py",
                        "integrations/local/peer.py"} or check.sha(verify.ROOT / name) != digest:
            raise ValueError("Runtime dependency changed")
    rows = runtime["traces"]
    labels = {label for label, r in rows.items() if r["restored"]}
    if labels != PLANS | INTERRUPTS | {"late"} or not runtime["stale_before_task"]:
        raise ValueError("Incomplete coverage of the active draft")
    if not (len(rows) == 26 and runtime["cache_scopes"] == 4 and runtime["static_prefixes"] == 1):
        raise ValueError("Unexpected task or cache coverage")
    samples = {name: rows[name] for name in sorted(labels)}
    wrong = {
        "reordered": ("missing", dict(samples["missing"], stages=["inspect", "context", "inspect"])),
        "lateAnswer": ("late", dict(samples["late"], exit=0)),
        "sentOnStop": ("stop", dict(samples["stop"], decisions=1, nonce_only=False,
                                    stages=samples["stop"]["stages"] + ["local"])),
    }
    return samples, wrong


def condition(name, row):
    # Only closed vocabulary can flow from the capture into a TLA+ expression.
    if name not in PLANS | INTERRUPTS | {"late"} or row["decisions"] not in (0, 1):
        raise ValueError("Unsupported projection")
    plan = name if name in PLANS else "pair"
    at = "authorize" if name in INTERRUPTS else "answer" if name == "late" else "none"
    fault = name if name in INTERRUPTS else "editC" if name == "late" else "none"
    operations = ["restore"]
    inspections = iter(("A", "B"))
    for op in row["stages"]:
        operations.append(next(inspections) if op == "inspect" else
                          {"authorize":"authorize", "local":"local", "context":"context"}[op])
    sequence = "<<" + ",".join(json.dumps(op) for op in operations) + ">>"
    tests = ["End", f'x.plan = "{plan}"', f'x.at = "{at}"', f'x.fault = "{fault}"',
             f"x.ops = {sequence}", "x.answered" if row["exit"] == 0 else "~x.answered",
             "x.sent # <<>>" if row["decisions"] else "x.sent = <<>>"]
    if row["nonce_only"]:
        tests.extend(["x.ops = Handshake", "~x.intent"])
    if name == "pair":
        tests.extend(['x.boundary = "narrow"', "x.nextView = {}", "x.nextKey = <<1,1>>"])
    if name == "ask":
        tests.append("~x.editable")
    if name == "missing":
        tests.append("x.staged = <<11>>")
    return r" /\ ".join(tests)


def graph():
    inputs = (verify.MODEL, verify.CFG, verify.REPORT, HERE/"verify.py", HERE/"runtime.py",
              HERE/"conform.py", CAPTURE)
    previous = json.loads(verify.REPORT.read_text())
    if previous["hashes"] != verify.bindings():
        raise ValueError("Formal inputs changed")
    return dict(inputs={p.name:check.sha(p) for p in inputs}, results={})


def run(jar):
    result = graph()
    samples, wrong = cases()
    source = verify.MODEL.read_text()
    for name, command, version in verify.bounded_engines(jar):
        found = {}
        for label, (case, row) in {**{key:(key, row) for key, row in samples.items()}, **wrong}.items():
            expr = condition(case, row)
            spec = source[:source.rindex("\n===")] + f"\nNoMatch == ~({expr})\n====\n"
            cfg = "SPECIFICATION Spec\nINVARIANT NoMatch\n"
            if label in wrong:
                size = check.run(command, verify.MODEL.stem, spec, cfg)
                if size != verify.GRAPHS["shipped"]:
                    raise ValueError("Incomplete negative control")
                found[label] = "unreachable"
            else:
                try:
                    found[label] = check.run(command, verify.MODEL.stem, spec, cfg, "NoMatch")["steps"]
                except Exception as error:
                    raise RuntimeError(f"{name} failed to replay {label}") from error
        result["results"][name] = found
        print(name, version, len(samples), "matched traces and", len(wrong), "rejected controls", flush=True)
    if result["results"]["tlc"] != result["results"]["tla-ts"]:
        raise ValueError("Replay disagreement")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, required=True)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    raw = json.dumps(run(args.tlc_jar), sort_keys=True, indent=2) + "\n"
    if args.record:
        with args.record.open("x") as target:
            target.write(raw)
    elif REPORT.read_text() != raw:
        raise SystemExit("Unexpected trace replay")
    print("Maximum child RSS (Linux KiB)", resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)

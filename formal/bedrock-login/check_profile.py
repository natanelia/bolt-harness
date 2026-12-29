#!/usr/bin/env python3
"""Compare the two finite-state checkers on the offline Bedrock sign-in model."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "selected")]
import check
from verify import bounded_engines, change

MODEL = HERE / "BedrockLogin.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (424, 292, 9)
MUTATIONS = {
    "cancel_switches": ("THEN s.want ELSE s.active", "THEN s.want ELSE s.want", "Preserve", 3),
    "overwrite_saved": ('IF action = "remember" THEN', 'IF ok THEN', "Remember", 3),
    "carry_grant": ('IF ok THEN "none" ELSE s.grant', 's.grant', "Reset", 3),
    "skip_authority": (r'    /\ s.typed /\ s.grant = s.want' + "\n", r'    /\ s.typed' + "\n", "Explicit", 6),
    "lost_logout": (r'    /\ s.active = s.want' + "\n", '    /\\ TRUE\n', "Current", 6),
    "ignore_policy": ('s.fault # "policy"', 'TRUE', "Current", 6),
    "ignore_project": ('s.fault # "project"', 'TRUE', "Current", 6),
    "ignore_files": ('s.fault # "files"', 'TRUE', "Current", 6),
    "ignore_vault": ('s.fault # "vault"', 'TRUE', "Current", 6),
    "ignore_expiry": ('s.fault # "expired"', 'TRUE', "Current", 6),
    "old_account": ('Append(@,s.active)', 'Append(@,"old")', "Bound", 6),
    "block_fresh_key": ('s.fault # "files" \\/ s.want = "paste"', 's.fault # "files"', "Available", 6),
    "stale_followup": ('IF CanSend THEN Append', r'IF CanSend \/ s.turn = 2 THEN Append', "Current", 9),
}
WITNESSES = {
    "TwoTurns": (r'End /\ s.sent = <<"iam","iam">>', 9),
    "ExpiredAfterFirst": (r'End /\ s.sent = <<"sso">> /\ s.turn = 2 /\ s.fault = "expired"', 9),
    "NewKey": (r'End /\ s.choice = "session" /\ s.saved = "old" /\ s.sent = <<"paste","paste">>', 9),
    "NoQuestion": (r'End /\ s.active = "iam" /\ ~s.typed /\ s.sent = <<>>', 4),
}


def cases():
    text = MODEL.read_text()
    config = CONFIG.read_text()
    rules = set(config.split("INVARIANTS")[1].split("PROPERTY")[0].split())
    if rules != {values[2] for values in MUTATIONS.values()}:
        raise ValueError("Every invariant needs a negative control")
    yield "graph", text, config, None, GRAPH
    for name, (old, new, invariant, length) in MUTATIONS.items():
        yield name, change(text, old, new), f"SPECIFICATION Spec\nINVARIANT {invariant}\n", invariant, length
    for name, (expression, length) in WITNESSES.items():
        invariant = "Unreachable" + name
        modified = text[:text.rindex("\n===")] + f"\n{invariant} == ~({expression})\n====\n"
        yield name, modified, f"SPECIFICATION Spec\nINVARIANT {invariant}\n", invariant, length


def suite(jar):
    inputs = [MODEL, CONFIG, Path(__file__).resolve(), HERE.parent / "check.py",
              HERE.parent / "selected/verify.py", HERE.parent / "package-lock.json"]
    report = dict(files={str(p.relative_to(HERE.parent)): check.sha(p) for p in inputs}, engines={})
    for name, command, version in bounded_engines(jar):
        row = report["engines"][name] = dict(version=version, mutations={}, witnesses={})
        for label, source, config, rule, length in cases():
            result = check.run(command, MODEL.stem, source, config, rule)
            expected = dict(violated=rule, steps=length) if rule else GRAPH
            if result != expected:
                raise ValueError(f"Unexpected {name} result for {label}: {result}")
            if rule:
                row["mutations" if label in MUTATIONS else "witnesses"][label] = result
            else:
                row.update(generated=result[0], distinct=result[1], depth=result[2])
        print(name, version, GRAPH, len(MUTATIONS), "mutations and", len(WITNESSES), "witnesses", flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, required=True)
    parser.add_argument("--record", type=Path, help="Write a new report to a fresh file")
    args = parser.parse_args()
    output = json.dumps(suite(args.tlc_jar), sort_keys=True, indent=2).encode() + b"\n"
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(output)
    elif REPORT.read_bytes() != output:
        raise SystemExit("Saved report differs from the current run")

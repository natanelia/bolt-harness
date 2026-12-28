#!/usr/bin/env python3
"""Exhaust both sibling layouts offline or check the saved evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "selected")]
import check
from check_sandboxed_chat import VERSIONS, read
from verify import bounded_engines, change

BASE = "f598db83a69efea52671386c8cf1682be4b1a964"
MODEL = HERE / "Sibling.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (858, 646, 8)
MUTATIONS = {
    "rename_patch": ("<<i,p.names[i],after[i]>>", "<<i,Paths[i],after[i]>>", "Stable", 2),
    "retain_open": ("!.opened = {}", "!.opened = p.opened", "Fresh", 5),
    "prefer_alias": (r"~p.clash /\ fits", "fits", "Rejection", 8),
    "allow_missing": (r"fits /\ present", "fits", "Rejection", 8),
    "ignore_collision": (r"valid /\ disjoint", "valid", "Rejection", 8),
    "ignore_count": ("Cardinality(p.opened) <= 4", "TRUE", "Rejection", 8),
    "ignore_archive": (r"13 \notin p.opened", "TRUE", "Rejection", 8),
    "refuse_siblings": ("launch == ~p.clash", r"launch == ~p.natural /\ ~p.clash", "Available", 4),
    "drop_helper": (r"p.work[i]>> : i \in p.opened", r"p.work[i]>> : i \in p.opened \ {2}", "Whole", 4),
    "return_on_error": ("IF launch THEN items ELSE {}", "items", "Whole", 8),
    "original_cwd": ("!.cwd = base", "!.cwd = dir", "Binding", 4),
    "flat_helper": ("<<i,paths[i],p.work[i]>>",
                    "<<i,IF i = 2 THEN p.names[i] ELSE paths[i],p.work[i]>>", "OneLayout", 4),
    "disk_fee": ("![2] = Restored(2)[3]", "![2] = 550", "Bytes", 8),
    "lose_project_edit": ("IF p.batch THEN Restored(1)[3] ELSE @", "@", "Bytes", 8),
}
WITNESSES = {
    "Bill": (r'p.turn = 1 /\ p.run /\ ~p.batch /\ p.cwd = <<"shop">> /\ '
             r'p.tree = {<<1,<<"shop","bill.mjs">>,10>>,<<2,<<"Cart Library","fees.mjs">>,585>>}', 4),
    "Other": (r'End /\ p.cmd = "label" /\ p.run /\ ~p.batch /\ p.cwd = <<"Cart Library">> /\ '
              r'p.tree = {<<3,<<"Cart Library","label.ts">>,30>>,<<4,<<"shop","values.ts">>,840>>}', 8),
    "Report": (r'End /\ p.cmd = "report" /\ p.run /\ p.cwd = <<"shop","rates">> /\ '
               r'p.tree = {<<6,<<"shop","rates","print.py">>,60>>,<<7,<<"other","rate.py">>,40>>}', 8),
    "BothEdits": (r'End /\ p.cmd = "copy" /\ p.run /\ p.batch /\ '
                  r'p.tree = {<<1,<<"project","bill.mjs">>,11>>,<<2,<<"folder1","fees.mjs">>,585>>}', 8),
    "Ambiguous": (r'End /\ p.cmd = "alias" /\ p.requested = {1,5} /\ ~p.run /\ p.tree = {}', 8),
    "Explicit": (r'End /\ p.cmd = "shadow" /\ p.run /\ p.entry = <<"shop","project","bill.mjs">>', 8),
    "Outside": (r'End /\ p.cmd = "bill" /\ p.requested = {1,2,8} /\ ~p.run /\ p.tree = {}', 8),
    "OutsideCopy": (r'End /\ p.cmd = "copy" /\ p.run /\ <<8,<<"folder2","far.py">>,80>> \in p.tree', 8),
}


def variants():
    source = MODEL.read_text(encoding="utf-8")
    config = CONFIG.read_text(encoding="utf-8")
    rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
    if set(rules) != {row[2] for row in MUTATIONS.values()}:
        raise ValueError("Each invariant needs a mutation")
    yield "graph", source, config, None, GRAPH
    for label, (old, new, rule, steps) in MUTATIONS.items():
        yield label, change(source, old, new), f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps
    for label, (expr, steps) in WITNESSES.items():
        rule = "Unreachable" + label
        text = source[:source.rindex("\n===")] + f"\n{rule} == ~({expr})\n====\n"
        yield label, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps


def bindings():
    local = (MODEL, CONFIG, Path(__file__).resolve(), HERE.parent / "check.py", HERE.parent / "recorded.py",
             HERE.parent / "selected/verify.py", HERE.parent / "check_sandboxed_chat.py",
             HERE.parent / "audit.py", HERE.parent / "package-lock.json")
    inputs = {p.relative_to(ROOT).as_posix(): check.sha(p) for p in local}
    for name in ("src/sandbox.rs", "src/sandbox/layout.rs", "src/sandbox/runner.rs",
                 "scripts/check_sandbox.py", "scripts/check_sandbox_layout.py"):
        body = subprocess.check_output(["git", "--no-lazy-fetch", "show", f"{BASE}:{name}"],
                                       cwd=ROOT, timeout=10)
        inputs[name] = hashlib.sha256(body).hexdigest()
    return inputs


def suite(jar=None, replay=None):
    """With no JAR, construct exact expectations for an offline audit."""
    engines = bounded_engines(jar) if jar else ((k, None, v) for k, v in VERSIONS.items())
    data = dict(revision=BASE, inputs=bindings(), engines={})
    for name, command, version in engines:
        row = data["engines"][name] = dict(version=version, mutations={}, witnesses={})
        for label, source, config, rule, size in variants():
            if replay and label != replay:
                continue
            expected = dict(violated=rule, steps=size) if rule else size
            if command:
                try:
                    actual = check.run(command, MODEL.stem, source, config, rule)
                except RuntimeError as error:
                    raise RuntimeError(f"{name} failed {label}") from error
                if actual != expected:
                    raise ValueError(f"{name} {label} returned {actual}, expected {expected}")
            else:
                actual = expected
            if rule:
                group = "mutations" if label in MUTATIONS else "witnesses"
                row[group][label] = actual
            else:
                row.update(generated=actual[0], distinct=actual[1], depth=actual[2])
        if command:
            summary = actual if replay else f"{GRAPH}, {len(MUTATIONS)} mutations, {len(WITNESSES)} witnesses"
            print(name, version, summary, flush=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path, nargs="?", const=REPORT)
    mode.add_argument("--tlc-jar", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--record", type=Path)
    output.add_argument("--replay", choices=[v[0] for v in variants()])
    args = parser.parse_args()
    if args.audit and (args.record or args.replay):
        parser.error("Audit only reads an existing report")
    data = read(args.audit) if args.audit else suite(args.tlc_jar, args.replay)
    if json.dumps(data, sort_keys=True) != json.dumps(suite(replay=args.replay), sort_keys=True):
        raise SystemExit("Incomplete or inconsistent sibling evidence")
    raw = json.dumps(data, sort_keys=True, indent=2).encode() + b"\n"
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(raw)
    elif args.audit:
        print("Matched revision, hashes, pinned engines, graph, mutations and witnesses")
    elif not args.replay and REPORT.read_bytes() != raw:
        raise SystemExit("Changed sibling evidence")


if __name__ == "__main__":
    main()

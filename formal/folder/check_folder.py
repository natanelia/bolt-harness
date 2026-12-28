#!/usr/bin/env python3
"""Check the folder model with both pinned offline engines or audit a saved report."""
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

BASE = "54f45bcea581f5a7ba893ddf0a3386c663619e45"
MODEL = HERE / "Folder.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (307, 254, 17)
# Each change must fail its own invariant at the expected shortest trace length.
MUTATIONS = {
    "missing_grant": (r"s.ticket # 0 /\ s.saved", "s.saved", "Access", 7),
    "any_grant": ("s.saved = s.ticket", "s.saved # 0", "Access", 7),
    "old_bytes": ("observed == [now", "observed == IF s.prior # {} THEN A ELSE [now", "Observed", 9),
    "always_check": (r"reuse == Here(observed) \in s.prior", "reuse == FALSE", "Visits", 9),
    "only_one_walk": (r"reuse == Here(observed) \in s.prior", "reuse == TRUE", "Visits", 4),
    "ignore_path": ("<<path,grant,t.root", "<<1,grant,t.root", "Visits", 9),
    "ignore_grant": ("<<path,grant,t.root", "<<path,1,t.root", "Visits", 9),
    "ignore_root": ("grant,t.root,t.inode", "grant,1,t.inode", "Visits", 9),
    "ignore_inode": ("t.root,t.inode,t.omitted", "t.root,10,t.omitted", "Visits", 9),
    "ignore_omitted": ("t.inode,t.omitted,t.files", "t.inode,1,t.files", "Visits", 9),
    "only_first_file": ("t.omitted,t.files>>", "t.omitted,t.files[1]>>", "Visits", 9),
    "unchanged_hit_count": ("t.omitted,t.files>>", "t.omitted,IF t.files[2] = 8 THEN A.files ELSE t.files>>",
                           "Visits", 9),
    "hash_draft": ("reuse == Here(observed)", "reuse == Here([observed EXCEPT !.files = view])", "Visits", 12),
    "after_command": ('"command","malformed","renew","newTask"', '"malformed","renew","newTask"', "Visits", 9),
    "after_bad_input": ('"command","malformed","renew","newTask"', '"command","renew","newTask"', "Visits", 9),
    "across_tasks": ('"command","malformed","renew","newTask"', '"command","malformed","renew"', "Visits", 11),
    "unchecked_read": (r"valid == Current /\ observed", "valid == observed", "Refusal", 11),
    "skip_check_entry": ("enter == Current\n           finish", "enter == TRUE\n           finish", "Visits", 10),
    "skip_check_exit": ('finish == s.event # "inCheck"', "finish == TRUE", "Refusal", 10),
    "changed_during_check": ("match == Here(s.disk) = Here(s.seen)", "match == TRUE", "Refusal", 10),
    "unsafe_tail": (r"observed.files[2] # 99 /\ ", "", "Refusal", 10),
    "wrong_overlay": (r"(~overlay \/ s.draft = s.path)", "TRUE", "Refusal", 11),
    "skip_display_check": ("IF Local THEN Current", "IF Local THEN TRUE", "Refusal", 9),
    "replace_private_pin": ("ELSE ~conflict", "ELSE TRUE", "Refusal", 12),
    "refuse_same_pin": (r"k[1] = s.path /\ k # proof", "k[1] = s.path", "Available", 10),
    "reuse_query": ("Hits(view,s.query)", "Hits(view,43)", "Answers", 9),
    "local_overlay": (r"overlay == ~Local /\ ", "overlay == ", "Answers", 5),
    "model_disk": ("Hits(view,s.query)", "Hits(observed.files,s.query)", "Answers", 11),
    "keep_failed": ("!.refs = IF Local THEN {} ELSE @", "!.refs = @", "Retention", 7),
    "unchecked_guard": (r"allow == Current /\ \A k", r"allow == \A k", "Rechecked", 11),
    "trust_old_pin": (r"Current /\ \A k \in s.refs : k = Proof(k[1],s.ticket,AtGuard(k[1]))",
                      "Current", "Rechecked", 11),
    "forget_prior_path": (r"\A k \in s.refs : k = Proof", r"\A k \in s.refs : k[1] = s.path => k = Proof",
                          "Rechecked", 17),
}
# Refute unreachability on the unchanged transition system.
WITNESSES = {
    "FirstMiss": (r'Result /\ Local /\ s.event = "first" /\ s.ok /\ s.result = {} /\ s.walks = 2', 5),
    "NewQuery": (r'End /\ Local /\ s.event = "query" /\ s.result = {1} /\ s.walks = 1', 9),
    "NewHit": (r'End /\ Local /\ s.event = "arrival" /\ s.result = {2} /\ s.walks = 2', 10),
    "PrivateEdit": (r'End /\ ~Local /\ s.event = "draft" /\ s.guarded /\ s.result = {1} /\ s.walks = 1', 11),
    "Masked": (r'End /\ s.event = "masked" /\ s.hits = {1} /\ ~s.ok /\ s.walks = 2', 11),
    "ChangedMiss": (r'End /\ ~Local /\ s.event = "side" /\ ~s.ok /\ s.hits = {} /\ s.walks = 2', 11),
    "NewApproval": (r'End /\ s.event = "renew" /\ s.ticket = 2 /\ s.prior = {} /\ s.ok /\ s.walks = 2', 10),
    "ForeignProof": (r'End /\ s.event = "foreign" /\ s.prior = {Proof(1,1,A)} /\ s.ok /\ s.walks = 2', 10),
    "LocalReturn": (r'End /\ Local /\ s.event = "return" /\ s.ok /\ s.walks = 2', 15),
    "ModelReturn": (r'End /\ ~Local /\ s.event = "return" /\ s.guarded /\ s.walks = 1', 17),
    "OtherStale": (r'End /\ s.event = "otherChanged" /\ s.ok /\ ~s.guarded /\ s.walks = 1', 17),
    "MixedReads": (r'End /\ Local /\ s.event = "mixed" /\ s.ok /\ s.result = {} /\ s.seen.files = <<41,7,0>> '
                   r'/\ s.disk.files = <<43,7,0>> /\ s.walks = 1', 9),
    "LateChange": (r'End /\ ~Local /\ s.event = "after" /\ s.ok /\ ~s.guarded', 11),
}


def cases():
    source, config = MODEL.read_text(), CONFIG.read_text()
    rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
    if set(rules) != {item[2] for item in MUTATIONS.values()}:
        raise ValueError("A safety property lacks a control")
    yield "graph", source, config, None, GRAPH
    for label, (old, new, rule, steps) in MUTATIONS.items():
        yield label, change(source, old, new), f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps
    for label, (expr, steps) in WITNESSES.items():
        rule = "Never" + label
        text = source[:source.rindex("\n===")] + f"\n{rule} == ~({expr})\n====\n"
        yield label, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps


def bindings():
    files = (MODEL, CONFIG, HERE / "check_folder.py", HERE.parent / "check.py", HERE.parent / "recorded.py",
             HERE.parent / "selected/verify.py", HERE.parent / "check_sandboxed_chat.py",
             HERE.parent / "audit.py", HERE.parent / "package-lock.json")
    inputs = {p.relative_to(ROOT).as_posix(): check.sha(p) for p in files}
    for name in ("src/chat.rs", "src/agent.rs", "src/sandbox.rs", "src/store/trust.rs", "src/source.rs",
                 "src/source/across.rs", "src/source/scan.rs", "src/source/scan/folder.rs",
                 "scripts/check_sandbox_folders.py", "scripts/check_sandbox_walks.py"):
        raw = subprocess.check_output(["git", "--no-lazy-fetch", "show", f"{BASE}:{name}"], cwd=ROOT, timeout=10)
        inputs[name] = hashlib.sha256(raw).hexdigest()
    return inputs


def suite(jar=None, replay=None):
    """Without a JAR, build only the exact expectations for an offline audit."""
    engines = bounded_engines(jar) if jar else ((k, None, v) for k, v in VERSIONS.items())
    data = dict(revision=BASE, inputs=bindings(), engines={})
    for name, command, version in engines:
        row = data["engines"][name] = dict(version=version, mutations={}, witnesses={})
        for label, source, config, rule, size in cases():
            if replay and replay != label:
                continue
            expected = dict(violated=rule, steps=size) if rule else size
            actual = expected
            if command:
                try:
                    actual = check.run(command, MODEL.stem, source, config, rule)
                except RuntimeError as exc:
                    raise RuntimeError(f"{name} failed {label}") from exc
                if actual != expected:
                    raise ValueError(f"{name} {label} returned {actual}, expected {expected}")
            if rule:
                row["mutations" if label in MUTATIONS else "witnesses"][label] = actual
            else:
                row.update(generated=actual[0], distinct=actual[1], depth=actual[2])
        if command:
            summary = actual if replay else f"{GRAPH}, {len(MUTATIONS)} mutations, {len(WITNESSES)} witnesses"
            print(name, version, summary, flush=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--audit", nargs="?", const=REPORT, type=Path)
    choice.add_argument("--tlc-jar", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--record", type=Path)
    output.add_argument("--replay", choices=[row[0] for row in cases()])
    args = parser.parse_args()
    if args.audit and (args.record or args.replay):
        parser.error("Audit only reads an existing report")
    actual = read(args.audit) if args.audit else suite(args.tlc_jar, args.replay)
    if json.dumps(actual, sort_keys=True) != json.dumps(suite(replay=args.replay), sort_keys=True):
        raise SystemExit("Incomplete or inconsistent folder evidence")
    raw = json.dumps(actual, sort_keys=True, indent=2).encode() + b"\n"
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(raw)
    elif args.audit:
        print("Matched revision, hashes, pinned engines, graph, mutations and witnesses")
    elif not args.replay and REPORT.read_bytes() != raw:
        raise SystemExit("Changed folder evidence")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Run both offline folder checkers, replay one case or audit the pinned evidence."""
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

BASE = "37d41ade39b95a1834e5cc1597a10ba4acad5f3d"
MODEL = HERE / "ObservedFolder.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (1104, 970, 8)
MUTATIONS = {
    "retain_monitor": ("!.active = FALSE", "!.active = @", "Release", 6),
    **{f"ignore_{w}": (f's.watch # "{w}"', "TRUE", "Coverage", 5)
       for w in ("offline", "unsupported", "partial", "device")},
    "exceed_limit": ("n < 256", "n <= 256", "Coverage", 5),
    **{f"quiet_{w}": ('s.notice = "empty"', rf's.notice \in {{"empty","{w}"}}', "Coverage", 5)
       for w in ("overflow", "lost", "error", "bytes")},
    "always_retry": (r"again == ~s.quiet \/ (Live /\ ~same)", "again == TRUE", "Walks", 7),
    "ignore_path": ("<<s.path,s.binding,s.seen>>", "<<1,s.binding,s.seen>>", "Walks", 7),
    "ignore_binding": ("<<s.path,s.binding,s.seen>>", "<<s.path,1,s.seen>>", "Walks", 7),
    "ignore_contents": ("<<s.path,s.binding,s.seen>>", "<<s.path,s.binding,Old>>", "Walks", 7),
    "grant_replaced": ("s.saved = Ticket", "s.saved # 0", "Access", 2),
    "skip_retry_entry": ("enter == Current\n           finish", "enter == TRUE\n           finish", "Walks", 8),
    "skip_retry_exit": ('finish == s.event # "inRetry"', "finish == TRUE", "Access", 8),
    "skip_final_check": ("allow == Current", "allow == TRUE", "Access", 7),
    "old_shortcut": (r"again == ~s.quiet \/ (Live /\ ~same)", r"again == Live /\ ~same", "Moving", 7),
    "ignore_guard_activity": ("again == ~s.quiet", r"again == (~Proof /\ ~s.quiet)", "Moving", 7),
    "accept_new_pin": (r"(Proof /\ ~same)", "FALSE", "Comparison", 7),
    "ignore_disagreement": ("agree == s.disk = s.seen", "agree == TRUE", "Comparison", 8),
    "reject_fallback": ('IF refuse THEN "end"', 'IF refuse \\/ ~s.quiet THEN "end"', "Available", 6),
    "stale_hits": ("s.seen[i] = 43", "Old[i] = 43", "Contents", 8),
    "old_revision": ('s.op = "tree" THEN s.seen', 's.op = "tree" THEN Old', "Contents", 7),
}
# Reachability checks negate these predicates on the unchanged transition system.
WITNESSES = {
    "Quiet": (r's.op = "folder" /\ s.event = "stable" /\ s.ok /\ s.walks = 1', 7),
    "FreshHit": (r's.op = "project" /\ s.ok /\ s.hits = {2} /\ s.walks = 2', 8),
    **{op.title() + w.title(): (rf's.op = "{op}" /\ s.event = "move" /\ s.watch = "{w}" '
                                 r'/\ ~s.ok /\ s.seen = Old /\ s.walks = 2', 7)
       for op in ("folder", "project", "guard", "tree") for w in ("flat", "write")},
    **{w.title(): (rf's.op = "folder" /\ s.event = "stable" /\ s.watch = "{w}" /\ s.ok /\ s.walks = 2', 8)
       for w in ("offline", "overflow", "partial")},
    "StalePin": (r'Proof /\ s.event = "side" /\ s.watch = "write" /\ s.walks = 1 /\ ~s.ok', 6),
    "NewGrant": (r's.op = "folder" /\ s.event = "binding" /\ s.quiet /\ s.walks = 2 /\ s.ok', 8),
    "SilentMove": (r's.op = "folder" /\ s.event = "move" /\ s.ok /\ s.hits = {} /\ s.disk = <<43,7>>', 7),
    "MissedWrite": (r'Proof /\ s.event = "hidden" /\ s.ok /\ s.quiet /\ s.seen # s.disk', 7),
    "AfterPoll": (r's.op = "project" /\ s.event = "afterPoll" /\ s.ok /\ s.seen # s.disk', 7),
}


def cases():
    source, config = MODEL.read_text(), CONFIG.read_text()
    if set(config.split("INVARIANTS")[1].split("PROPERTY")[0].split()) != {x[2] for x in MUTATIONS.values()}:
        raise ValueError("Every invariant requires a control")
    yield "graph", source, config, None, GRAPH
    for label, (old, new, rule, steps) in MUTATIONS.items():
        yield label, change(source, old, new), f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps
    for label, (predicate, steps) in WITNESSES.items():
        rule = "Never" + label
        text = source[:source.rindex("\n===")] + f"\n{rule} == ~(End /\\ {predicate})\n====\n"
        yield label, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps


def bindings():
    local = (MODEL, CONFIG, HERE / "check_observed.py", HERE.parent / "check.py", HERE.parent / "recorded.py",
             HERE.parent / "selected/verify.py", HERE.parent / "check_sandboxed_chat.py",
             HERE.parent / "audit.py", HERE.parent / "package-lock.json")
    inputs = {p.relative_to(ROOT).as_posix(): check.sha(p) for p in local}
    for name in ("src/source/scan.rs", "src/source/scan/activity.rs", "src/source/scan/folder.rs",
                 "scripts/check_sandbox_moves.py"):
        raw = subprocess.check_output(["git", "--no-lazy-fetch", "show", f"{BASE}:{name}"], cwd=ROOT, timeout=10)
        inputs[name] = hashlib.sha256(raw).hexdigest()
    return inputs


def suite(jar=None, replay=None):
    engines = bounded_engines(jar) if jar else ((k, None, v) for k, v in VERSIONS.items())
    data = dict(revision=BASE, inputs=bindings(), engines={})
    for name, command, version in engines:
        row = data["engines"][name] = dict(version=version, mutations={}, witnesses={})
        for label, source, config, rule, size in cases():
            if replay and replay != label:
                continue
            expected = dict(violated=rule, steps=size) if rule else size
            try:
                result = check.run(command, MODEL.stem, source, config, rule) if command else expected
            except RuntimeError as exc:
                raise RuntimeError(f"{name} failed {label}") from exc
            if result != expected:
                raise ValueError(f"{name} {label} returned {result}, expected {expected}")
            if rule:
                row["mutations" if label in MUTATIONS else "witnesses"][label] = result
            else:
                row.update(generated=result[0], distinct=result[1], depth=result[2])
        if command:
            summary = result if replay else f"{GRAPH}, {len(MUTATIONS)} mutations, {len(WITNESSES)} witnesses"
            print(name, version, summary, flush=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", nargs="?", const=REPORT, type=Path)
    mode.add_argument("--tlc-jar", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--record", type=Path)
    output.add_argument("--replay", choices=[row[0] for row in cases()])
    args = parser.parse_args()
    if args.audit and (args.record or args.replay):
        parser.error("Audit only reads an existing report")
    data = read(args.audit) if args.audit else suite(args.tlc_jar, args.replay)
    if json.dumps(data, sort_keys=True) != json.dumps(suite(replay=args.replay), sort_keys=True):
        raise SystemExit("Incomplete or inconsistent activity evidence")
    raw = json.dumps(data, sort_keys=True, indent=2).encode() + b"\n"
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(raw)
    elif args.audit:
        print("Matched revision, hashes, pinned engines, graph, mutations and witnesses")
    elif not args.replay and REPORT.read_bytes() != raw:
        raise SystemExit("Changed activity evidence")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Replay the bounded compact reader protocol with both pinned offline checkers."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
FORMAL = ROOT / "formal"
sys.path.insert(0, str(FORMAL))
import check
from check_sandboxed_chat import VERSIONS, read

MODEL = HERE / "CompactReader.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (38984, 19510, 35)
ISSUE = r'CanIssue == (Open \/ Draining) /\ s.gate = "pass" /\ Room'
# Alter one guard only. The designated invariant must fail at the expected
# shortest trace length. Syntax errors and unrelated failures do not count.
MUTATIONS = {
    "unfit_read": (ISSUE, ISSUE.replace('= "pass"', r'\in {"pass","reject"}'), "Admitted", 3),
    "send_past_tail": ('IF s.issued + 1 = s.count THEN "spent" ELSE "token"', '"token"', "Admitted", 3),
    "commit_any_success": (r'Ready(s.written) /\ s.written \in s.ok',
                           r'Ready(s.written) /\ s.written < s.issued /\ s.ok # {}', "Ordered", 7),
    "two_reads_in_lane": (r'LaneFree == s.issued < s.width \/ (s.issued - s.width) \in s.ok',
                          "LaneFree == TRUE", "OneRead", 7),
    "reuse_failed_lane": (r'(s.issued - s.width) \in s.ok', r'(s.issued - s.width) \in Done', "Lane", 8),
    "writer_ahead": (r'(~Own(s.issued) \/ s.issued = Tail(s.written))', "TRUE", "Caller", 10),
    "collect_too_soon": (r'Ready(s.written) /\ s.written \in s.ok', r's.written \in s.ok', "Collected", 5),
    "extra_frame": (ISSUE, ISSUE.removesuffix(r" /\ Room"), "Bounded", 8),
    "overflow_reply": (r'{"reject", "invalid"} /\ Room', '{"reject", "invalid"}', "Bounded", 8),
    "prefer_disconnect": (r'IF s.written \in s.failed THEN "error"',
                          r'IF s.written \in s.failed /\ s.gate # "lost" THEN "error"', "Outcome", 6),
    "ignore_cancellation": (ISSUE, ISSUE.replace("(Open", r'(Open \/ s.result = "cancelled"'), "Frozen", 4),
    "early_join": (r'Join == ~Open /\ ~s.joined /\ Busy = {}', r'Join == ~Open /\ ~s.joined', "Drained", 5),
    "hold_broken_gate": ('Blocked == s.gate \\in {"unfit", "fault", "lost"}',
                         r'Blocked == s.gate \in {"unfit", "fault"}', "Progress", 2),
    "wait_for_absent_writer": ("Tail(i) >= s.count", r"(s.count = 0 \/ Tail(i) = s.count)", "Progress", 4),
}

# Negate each predicate in a separate run. A counterexample proves that
# the schedule is reachable without injecting the fault from a mutation.
WITNESSES = {
    "Empty": (r's.count = 0 /\ s.result = "complete" /\ s.joined', 3),
    "OneHelperTail": (r's.width = 2 /\ s.pages = 1 /\ s.count = 5 /\ s.result = "complete" /\ s.joined', 23),
    "TwoHelperTail": (r's.width = 3 /\ s.pages = 2 /\ s.count = 8 /\ s.result = "complete" /\ s.joined', 35),
    "Concurrent": (r'Open /\ s.width = 3 /\ s.pages = 1 /\ Busy = {0,1,2}', 7),
    "TwoPages": (r'Open /\ s.width = 3 /\ s.pages = 2 /\ s.written = 0 /\ Busy = {2,3,4}', 13),
    "BlockedReply": (r'Open /\ s.width = 3 /\ s.pages = 1 /\ s.gate = "reject" /\ ~Room', 9),
    "LateFallback": (r's.width = 3 /\ s.pages = 1 /\ s.result = "fallback" /\ s.written = 4 /\ s.joined', 21),
    "OrderedFaults": (r's.width = 3 /\ s.result = "error" /\ s.failed = {0,2} /\ s.written = 0 /\ s.joined', 12),
    "FaultBeforeDrop": (r's.width = 3 /\ s.result = "error" /\ s.gate = "lost" /\ s.written = 1 /\ s.joined', 11),
    "FaultBeforeGap": (r's.width = 3 /\ s.result = "error" /\ s.gate = "unfit" /\ s.written = 1 /\ s.joined', 12),
    "DropAfterWrap": (r'Open /\ s.width = 2 /\ s.issued = 2 /\ s.failed = {0} /\ s.gate = "lost"', 7),
    "DropOnly": (r's.width = 3 /\ s.result = "interrupted" /\ s.written = 1 /\ s.joined', 8),
    "CancelBusy": (r's.result = "cancelled" /\ Busy = {0,1,2}', 8),
    "ClosingReads": (r's.width = 3 /\ s.pages = 1 /\ s.count = 5 /\ s.result = "error" /\ s.joined '
                     r'/\ s.sealed[1] = 3 /\ s.issued = 5', 20),
}


def cases():
    source, config = MODEL.read_text(), CONFIG.read_text()
    rules = set(config.split("INVARIANTS")[1].split("PROPERTY")[0].split())
    if rules != {m[2] for m in MUTATIONS.values()}:
        raise ValueError("Each invariant must have a control")
    yield "graph", source, config, None, GRAPH
    for name, (site, change, rule, steps) in MUTATIONS.items():
        if source.count(site) != 1 or site == change:
            raise ValueError("Review mutation " + name)
        yield name, source.replace(site, change), f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps
    for name, (predicate, steps) in WITNESSES.items():
        rule = "Never" + name
        text = source[:source.rindex("\n===")] + f"\n{rule} == ~({predicate})\n====\n"
        yield name, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps


def inputs():
    paths = (MODEL, CONFIG, HERE / "check_compact.py", HERE.parent / "reader.patch", HERE.parent / "prepare.py",
             FORMAL / "check.py", FORMAL / "recorded.py", FORMAL / "check_sandboxed_chat.py",
             FORMAL / "audit.py", FORMAL / "package-lock.json")
    return {p.relative_to(ROOT).as_posix(): check.sha(p) for p in paths}


def suite(jar=None, replay=None):
    engines = list(check.engines(jar)) if jar else [(key, None, version) for key, version in VERSIONS.items()]
    if jar and (len(engines) != len(VERSIONS) or {key: version for key, _, version in engines} != VERSIONS
                or any(not command for _, command, _ in engines)):
        raise ValueError("Both pinned checkers are required")
    result = dict(inputs=inputs(), engines={})
    for engine, command, version in engines:
        if command and engine == "tlc":
            command.insert(1, "-XX:TieredStopAtLevel=1")
        details = result["engines"][engine] = dict(version=version, mutations={}, witnesses={})
        for name, text, cfg, rule, size in cases():
            if replay and replay != name:
                continue
            expected = dict(violated=rule, steps=size) if rule else size
            try:
                actual = check.run(command, MODEL.stem, text, cfg, rule) if command else expected
            except RuntimeError as exc:
                raise RuntimeError(f"{engine} failed on {name}") from exc
            if actual != expected:
                raise ValueError(f"{engine} {name} expected {expected}, observed {actual}")
            if not rule:
                details.update(generated=actual[0], distinct=actual[1], depth=actual[2])
            else:
                details["mutations" if name in MUTATIONS else "witnesses"][name] = actual
        if command:
            print(engine, version, replay or f"{GRAPH}, {len(MUTATIONS)} mutations, {len(WITNESSES)} witnesses",
                  flush=True)
    return result


def validate(data, replay=None):
    if json.dumps(data, sort_keys=True, allow_nan=False) != json.dumps(suite(replay=replay), sort_keys=True):
        raise ValueError("Incomplete or changed reader evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--tlc-jar", type=Path)
    command.add_argument("--audit", type=Path, nargs="?", const=REPORT)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--record", type=Path)
    target.add_argument("--replay", choices=[c[0] for c in cases()])
    args = parser.parse_args()
    if args.audit:
        if args.record or args.replay:
            parser.error("Audit only reads a report")
        validate(read(args.audit))
        print("Matched inputs, two engines, complete graph, controls and witnesses")
        return
    data = suite(args.tlc_jar, args.replay)
    validate(data, args.replay)
    content = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    if args.record:
        with args.record.open("xb") as f:
            f.write(content)
    elif not args.replay and REPORT.read_bytes() != content:
        raise ValueError("Report changed")


if __name__ == "__main__":
    main()

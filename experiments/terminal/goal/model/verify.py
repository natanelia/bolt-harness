#!/usr/bin/env python3
"""Bound a goal-first chat turn, then require named counterexamples and reachable end states."""
import argparse
import json
from pathlib import Path
import sys

MODEL = Path(__file__).resolve().with_name("TaskPreview.tla")
CONFIG = MODEL.with_suffix(".cfg")
EXPECTED = (629, 344, 11)
DRIFT = ("task", "mode", "root", "name", "identity", "bytes", "permissions",
         "inventory", "test", "route", "policy")
MUTATIONS = {
    "keep_authority": ('!.grant = FALSE', '!.grant = q.grant', "Consumed"),
    "skip_recheck": (r'start == q.grant /\ same', 'start == q.grant', "Bound"),
    "after_cancel": (r'/\ d # "cancel"', '', "Bound"),
    "after_budget": (r'/\ d # "budget"', '', "Bound"),
    "arbitrary_guest": (r'check == patch /\ q.plan = "selected"', 'check == patch', "Frozen"),
    "force_run": ('step == IF defer THEN "before" ELSE IF check THEN "after"', 'step == IF op = "run" THEN "after" ELSE IF check THEN "after"',
                  "Requested"),
    "skip_baseline": (r'IF q.plan = "selected" /\ q.mode = "fix" THEN "before" ELSE "act"', '"act"', "Meaningful"),
    "early_baseline": (r'IF q.plan = "selected" /\ q.mode = "fix" THEN "before"', 'IF q.plan = "selected" THEN "before"', "Deferred"),
    "chat_skips_baseline": (r'defer == check /\ q.mode = "chat"', 'defer == FALSE', "Meaningful"),
    "skip_candidate": ('step == IF defer THEN "before" ELSE IF check THEN "after"', 'step == IF defer THEN "before" ELSE IF check THEN "show"', "Complete"),
    "ask_edits": (r'patch == q.mode \in {"chat","fix"} /\ op = "patch"', 'patch == op = "patch"', "Private"),
    "test_edit": (r'patch == q.mode \in {"chat","fix"} /\ op = "patch"', r'patch == q.mode \in {"chat","fix"} /\ op \in {"patch","editTest"}', "Private"),
    "fix_becomes_answer": (r'reply == q.mode \in {"chat","ask"} /\ op = "answer"', 'reply == op = "answer"', "ReadOnly"),
    "host_write": ('!.hostWrite = FALSE', '!.hostWrite = op = "write"', "Unpublished"),
    "implicit_export": ('!.exported = FALSE', '!.exported = accept', "Unpublished"),
    "invisible_success": ('show == gate = "current"', 'show == FALSE', "Visible"),
    "no_test_passes": (r'!.verified = show /\ good', r'!.verified = show /\ (good \/ q.edited)', "Independent"),
    "stale_result": (r'!.verified = show /\ good', '!.verified = good', "Independent"),
}
# Removing a single equality input must permit a concrete stale dispatch.
for field in DRIFT:
    MUTATIONS["omit_" + field] = (f'd = "{field}"', 'FALSE', "Bound")

for field, faults, assignment, rule in (
    ("choose", ("1", "2", "buffered", "model", "cancel"), r'open == key \in {"chat","ask","fix"}', "LocalOnly"),
    ("capture", ("oversize", "stale", "revoked"), r'fits == plan \in {"none","selected"}', "Bounded"),
    ("approve", ("buffered", "pasted", "model", "cancel", "unflushed", "changed", "policy"),
     'grant == key = "fresh"', "Fresh"),
    ("read", ("outside", "cancel", "revoked"), 'allow == read = "inside"', "InScope"),
    ("baseline", ("startup", "missing", "pass"), 'IF result = "assertion"', "Meaningful"),
    ("grade", ("failed", "missing", "otherRevision", "newSkip", "modelClaim"),
     r'good == q.before = "assertion" /\ q.after = "full"', "Independent"),
    ("show", ("changed", "revoked", "cancel", "unresolved"), 'show == gate = "current"', "Current"),
    ("review", ("none", "model", "buffered"), 'accept == decision = "human"', "Human"),
):
    name = {"choose": "key", "capture": "plan", "approve": "key", "baseline": "result",
            "grade": "q.after", "show": "gate", "review": "decision"}.get(field, field)
    for fault in faults:
        alternative = rf'{name} = "{fault}"'
        # Keep a failed or missing result in the candidate comparison.
        # A top-level disjunction would mix TLA+ operators of equal priority.
        if field == "grade":
            altered = assignment.replace('q.after = "full"', rf'(q.after = "full" \/ {alternative})')
        else:
            altered = assignment + rf' \/ {alternative}'
        MUTATIONS[field + "_" + fault] = (assignment, altered, rule)

PROBES = {
    "BeforeFiles": r'q.mode = "buffered" /\ ~q.opened',
    "TooLarge": r'q.plan = "oversize" /\ q.preview = <<>>',
    "BetweenPrompts": r'q.opened /\ q.key = "changed" /\ ~q.started',
    "AgentCannotGrant": r'q.key = "model" /\ ~q.started',
    "SameBytesNewFile": r'q.key = "fresh" /\ q.drift = "identity" /\ ~q.started',
    "OtherAccount": r'q.drift = "route" /\ ~q.started',
    "RevokedAfterApproval": r'q.drift = "policy" /\ ~q.started',
    "Stopped": r'q.started /\ q.read = "cancel" /\ ~q.inspected',
    "ChatQuestion": r'q.mode = "chat" /\ q.plan = "selected" /\ q.shown /\ q.answer /\ q.before = "none"',
    "ChatRepair": r'q.mode = "chat" /\ q.verified /\ q.edited /\ q.before = "assertion"',
    "ChatBaselineStops": r'q.mode = "chat" /\ q.op = "patch" /\ q.before = "startup" /\ ~q.edited',
    "ReadAnswer": r'q.shown /\ q.answer /\ ~q.edited /\ ~q.verified /\ q.before = "none"',
    "ReadOnlyBlocked": r'q.mode = "ask" /\ q.op = "patch" /\ ~q.edited',
    "Protected": r'q.op = "editTest" /\ q.plan = "selected" /\ ~q.edited',
    "Startup": r'q.before = "startup" /\ ~q.edited',
    "Proposal": r'q.shown /\ q.edited /\ q.after = "none" /\ ~q.verified',
    "Lost": r'q.shown /\ q.after = "missing" /\ ~q.verified',
    "LateChange": r'q.gate = "changed" /\ q.after = "full" /\ ~q.shown /\ ~q.verified',
    "Checked": r'q.before = "assertion" /\ q.after = "full" /\ q.verified /\ q.review = "none" /\ ~q.accepted',
    "Human": r'q.verified /\ q.accepted /\ ~q.exported /\ ~q.hostWrite',
    "NoUpgrade": r'q.accepted /\ q.after = "failed" /\ ~q.verified',
}


def coverage():
    """Count unique prefixes of the transition tree, with a self-loop at each leaf."""
    paths = []

    def extend(prefix, faults, success):
        paths.extend((*prefix, (success, i)) for i in range(faults))
        return (*prefix, success)

    paths.extend([("1",), ("2",), ("buffered",), ("model",), ("cancel",)])
    for mode in ("chat", "ask", "fix"):
        paths.extend([(mode, "oversize"), (mode, "stale"), (mode, "revoked")])
        for plan in (("none",) if mode == "ask" else ("none", "selected")):
            p = extend((mode, plan), 7, "fresh")
            p = extend(p, len(DRIFT) + 2, "same")
            p = extend(p, 3, "inside")
            if plan == "selected" and mode == "fix":
                p = extend(p, 3, "assertion")
            paths.extend((*p, op) for op in ("editTest", "run", "write", "cancel"))
            answer, patch = (*p, "answer"), (*p, "patch")
            paths.append(answer if mode == "fix" else extend(answer, 4, "current"))
            if mode == "ask":
                paths.append(patch)
                continue
            if plan == "selected" and mode == "chat":
                patch = extend(patch, 3, "assertion")
            for record in ([(*patch, i) for i in range(6)] if plan == "selected" else [patch]):
                view = extend(record, 4, "current")
                paths.extend((*view, i) for i in range(4))
    if len(set(paths)) != len(paths):
        raise ValueError("Duplicated terminal path")
    prefixes = {path[:i] for path in paths for i in range(1 + len(path))}
    return len(prefixes) + len(paths), len(prefixes), 1 + max(map(len, paths))


def variants(source, config):
    body, marker, end = source.rsplit("\n", 2)
    if set(marker) != {"="} or end:
        raise ValueError("Unexpected module terminator")
    for label, (site, replacement, rule) in MUTATIONS.items():
        if source.count(site) != 1 or replacement == site or rule not in config.split():
            raise ValueError(f"Invalid {label} mutation site {site!r}, hits {source.count(site)}")
        yield "mutations", label, source.replace(site, replacement), rule
    for label, state in PROBES.items():
        rule = "Unreachable" + label
        assertion = rf'{rule} == ~(q.pc = "done" /\ {state})'
        yield "witnesses", label, f"{body}\n{assertion}\n{marker}\n", rule


def audit(directory):
    """Check both full reports and every expected invariant without starting an engine."""
    import hashlib
    sys.path.insert(0, str(Path("scripts").resolve(strict=True)))
    from audit_formal8 import compare_pair, ENGINES

    def unique(entries):
        pairs = dict(entries)
        if len(entries) != len(pairs):
            raise ValueError("Duplicate evidence field")
        return pairs

    files = {p.name: p.read_bytes() for p in (MODEL, CONFIG)}
    expected = {"mutations": {k: rule for k, (_, _, rule) in MUTATIONS.items()},
                "witnesses": {k: "Unreachable" + k for k in PROBES}}
    for filename in ENGINES:
        with (directory / filename).open("rb") as f:
            files[filename] = f.read(262145)
        if len(files[filename]) > 262144:
            raise ValueError("Oversized report")
        row = json.loads(files[filename], object_pairs_hook=unique)
        if set(row) != {"engine", "version", "model", "config", "generated", "distinct", "depth", *expected}:
            raise ValueError("Unexpected fields in " + filename)
        if not all(type(row[key]) is int for key in ("generated", "distinct", "depth")):
            raise ValueError("Invalid graph size")
        for group, rules in expected.items():
            if set(row[group]) != set(rules):
                raise ValueError("Incomplete " + group)
            for label, rule in rules.items():
                outcome = row[group][label]
                if (set(outcome) != {"steps", "violated"} or outcome["violated"] != rule or
                        type(outcome["steps"]) is not int or not 1 <= outcome["steps"] <= EXPECTED[2]):
                    raise ValueError("Invalid control " + label)
    totals = compare_pair(MODEL.stem, files, "",
                          [*EXPECTED, len(MUTATIONS), len(PROBES)])
    totals["driver_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formal", type=Path, default=Path("formal"))
    parser.add_argument("--tlc-jar", type=Path, help="Choose the pinned TLC version instead of tla-ts.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--static", action="store_true", help="Only count paths and validate mutation sites.")
    mode.add_argument("--audit", type=Path, help="Compare a folder of saved reports without launching engines.")
    mode.add_argument("--model-only", action="store_true", help="Omit mutations and probes.")
    args = parser.parse_args()
    source, config = (p.read_text(encoding="utf-8") for p in (MODEL, CONFIG))
    cases = list(variants(source, config))
    expected = coverage()
    if expected != EXPECTED or len({text for _, _, text, _ in cases}) != len(cases):
        raise ValueError(f"Unexpected graph {expected} or duplicate variants")
    if args.audit:
        print(json.dumps(audit(args.audit), indent=2))
        return
    if args.static:
        print(json.dumps(dict(expected=expected, mutations=len(MUTATIONS), witnesses=len(PROBES), engines_run=0)))
        return
    sys.path.insert(0, str(args.formal.resolve(strict=True)))
    from check import engines, require, run, sha

    engine, cmd, version = list(engines(args.tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    stats = run(cmd, MODEL.stem, source, config)
    require(stats == expected, f"Unexpected graph {stats}, expected {expected}")
    report = dict(engine=engine, version=version, generated=stats[0], distinct=stats[1],
                  depth=stats[2], model=sha(MODEL), config=sha(CONFIG), mutations={}, witnesses={})
    if not args.model_only:
        for group, label, text, rule in cases:
            report[group][label] = run(cmd, MODEL.stem, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

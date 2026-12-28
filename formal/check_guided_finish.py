#!/usr/bin/env python3
"""Verify one guided replacement, its optional conclusion and the Trusted save boundary."""
import argparse
from functools import partial
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from audit import unique
from check import engines, run, schedule

MODEL = HERE / "GuidedFinish.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (1084, 619, 10)  # generated, distinct, complete depth
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}


def drop_guard(field, names, invariant, steps):
    """Weaken a single set exclusion by exactly one case, not the entire set."""
    names = names.split()

    def guard(items):
        return field + r' \notin {' + ",".join(f'"{n}"' for n in items) + "}"

    return {f"allow_{key}": (guard(names), guard([n for n in names if n != key]), invariant, steps)
            for key in names}


# Each mutation must fail *its named rule*, on the exact shortest trace.
MUTANTS = {
    "implicit": ('f = "omitted" -> "plain"', 'f = "omitted" -> "pair"', "Shape", 2),
    "blanket_fallback": ('[] OTHER -> "reject"\nWire', '[] OTHER -> "plain"\nWire', "Shape", 2),
    "long_summary": ("summary <= 512", "summary <= 513", "Shape", 2),
    "truncate_summary": ("summary <= 512", "summary < 512", "Shape", 2),
    "long_replacement": ("bytes <= 1024 ->", "bytes <= 1025 ->", "Shape", 2),
    "truncate_replacement": ("bytes <= 1024 ->", "bytes < 1024 ->", "Shape", 2),
    "empty_batch": ("count = 1", "count <= 1", "Shape", 2),
    "many_edits": ("count = 1", "count >= 1", "Shape", 2),
    **drop_guard("f", "null number blank sensitive unknown", "Shape", 2),
    **drop_guard("f", "replace delete emptyOld", "Shape", 2),
    **drop_guard("f", "oldCR oldLF newCR newLF unsafeEdit", "Shape", 2),
    "first_only": (r"first > 0 /\ ~later", "first > 0", "Unique", 2),
    "skip_overlaps": ("j >= first+1", "j >= first+Len(old)", "Unique", 2),
    "drop_last_position": ("i+Len(old) <= Len(body)+1", "i+Len(old) <= Len(body)", "Unique", 2),
    "wrong_result": (r"\o <<3>>", r"\o <<1>>", "Preserve", 2),
    "lose_suffix": ("SubSeq(body,i+Len(old),Len(body))", "<<>>", "Preserve", 2),
    "lose_prefix": ("SubSeq(body,1,i-1)", "<<>>", "Preserve", 2),
    "offer_contract": (r"/\ ~Required(e)", "", "Offered", 2),
    "offer_explanation": (r'/\ e # "explain"', "", "Offered", 2),
    "wide_line": ("bytes <= 1024\n", "bytes <= 1025\n", "Offered", 2),
    "no_room": ('"noRoom","minimal","auto"', '"minimal","auto"', "Offered", 2),
    **drop_guard("e", "priorEdit branch parent session follow recipe", "Offered", 2),
    **drop_guard("e", "deletion problem", "Offered", 2),
    **drop_guard("e", "noSpan several protected wide", "Offered", 2),
    "vary_schema": ("schema |-> e", 'schema |-> trust /\\ e', "Stable", 2),
    "prior_turn": ("p.cue = p.turn\n", "p.cue > 0\n", "Current", 3),
    "tool_is_grant": ("pair == p.grant", "pair == p.schema", "Current", 3),
    "generic_chat": ("pair == p.grant /\\ Eligible(e)", "pair == p.grant", "Current", 3),
    "accept_every_span": (r"OneLine(e) /\ p.cue", "p.cue", "Current", 3),
    "schema_is_offer": ("pair == p.grant /\\ Eligible(e) /\\ OneLine(e) /\\ p.cue = p.turn",
                        "pair == p.schema", "Blocked", 3),
    "start_check_early": ("baseline == valid /\\ p.required", "baseline == p.required", "Blocked", 3),
    "revoke_ignored": (r"e \notin WaitFaults", 'e \\notin (WaitFaults \\ {"revoked"})', "Blocked", 3),
    "same_rights": (r"e \notin WaitFaults", 'e \\notin (WaitFaults \\ {"renewed"})', "Blocked", 3),
    "unsettled_reply": (r"e \notin WaitFaults", 'e \\notin (WaitFaults \\ {"pending"})', "Blocked", 3),
    "forget_pending": ('!.unresolved = e = "pending"', "!.unresolved = FALSE", "NoEffect", 3),
    "drop_unpaired": ('p.parsed = "plain" \\/', '', "Ordinary", 3),
    "failed_baseline": (r'/\ e # "baseFail"', "", "Exact", 5),
    **drop_guard("e", "badBase badSpan oldSpan spanDigest", "Exact", 5),
    **drop_guard("e", "same fileLimit replay", "Exact", 5),
    **drop_guard("e", "noEdits changed", "Exact", 5),
    **drop_guard("p.test", "sealGuard sync", "Exact", 5),
    "first_match": ("At(body,old) > 0", "Hits(body,old) # {}", "Exact", 5),
    "absent_old": ("At(body,old) > 0", "TRUE", "Exact", 5),
    "early_prose": ('!.pc = IF next THEN "seal"', '!.summary = next, !.pc = IF next THEN "seal"',
                    "PrivateFirst", 4),
    "after_guard": ("done == current /\\", "done ==", "Conclusion", 6),
    "implicit_finish": ('e = "laterFinish")', 'e \\in {"laterFinish","omitted"})', "Conclusion", 6),
    "prose_verifies": ("!.verified = passed,", '!.verified = (passed \\/ e = "claim"),', "NoPromotion", 6),
    **drop_guard("e", "checkFail missingCheck", "NoPromotion", 6),
    "charge_extra": ("OTHER -> p.calls", 'OTHER -> p.calls+1', "Calls", 6),
    "partial_only": ("partial /\\ p.finished", "partial", "Explicit", 7),
    "commit_missing": ("start == synced /\\", "start ==", "Accounted", 7),
    "ignore_problem": ("ready == clean /\\", "ready ==", "Accounted", 7),
    "ignore_effect": ("clean /\\ resolved /\\", "clean /\\", "Accounted", 7),
    **drop_guard("e", "wrongGrant deny", "Accounted", 7),
    **drop_guard("e", "drift unsupported wrongTarget wrongCandidate limit", "Accounted", 7),
    "lost_original": ("intent == copied /\\", "intent ==", "Durable", 8),
    **drop_guard("e", "revokeBeforeIntent staleBase", "Durable", 8),
    **drop_guard("e", "shortIntent intentSync", "Durable", 8),
    **drop_guard("e", "lateRevoke lateRenew latePolicy", "Fresh", 9),
    **drop_guard("e", "preimage staged", "Fresh", 9),
    **drop_guard("e", "race crash", "Lost", 9),
    "skip_postimage": ('identity == e # "postimage"', 'identity == TRUE', "Acknowledged", 10),
    **drop_guard("e", "torn lost syncFailure corrupt", "Acknowledged", 10),
    "hide_uncertainty": ("!.unresolved = ~complete", "!.unresolved = FALSE", "Recovery", 10),
    "lose_late_stop": ("!.lateStop = e \\in Late", "!.lateStop = FALSE", "Stop", 10),
    "accept_private": ("!.receipt = synced,", "!.deliveredVerified = p.verified, !.receipt = synced,",
                       "Verdict", 7),
    "accept_unknown": (r"complete /\ e \notin Late /\ p.verified", r"e \notin Late /\ p.verified",
                       "Verdict", 10),
    "accept_late": (r"complete /\ e \notin Late /\ p.verified", r"complete /\ p.verified", "Verdict", 10),
    "accept_summary": (r"complete /\ e \notin Late /\ p.verified", r"complete /\ e \notin Late",
                       "Verdict", 10),
    "always_decline": ("start == synced", "start == FALSE /\\ synced", "Complete", 7),
}

PROBES = {
    "Overlap": (r'p.kind = "find" /\ p.body = <<1,1,1>> /\ p.old = <<1,1>> /\ p.index = 0', 2),
    "Middle": (r'p.kind = "find" /\ p.body = <<1,2,1>> /\ p.result = <<1,3,1>>', 2),
    "Unguided": (r'Flow /\ p.test = "minimal" /\ Terminal /\ ~p.admitted', 3),
    "ReadOnly": (r'Flow /\ p.test = "read" /\ p.schema /\ Terminal /\ ~p.admitted', 3),
    "Generic": (r'Flow /\ p.test = "contract" /\ p.cue = p.turn /\ Terminal /\ ~p.before', 3),
    "StaleOffer": (r'Flow /\ p.test = "oldCue" /\ p.cue = 1 /\ p.turn = 2 /\ Terminal /\ ~p.admitted', 3),
    "Renewed": (r'Flow /\ p.test = "renewed" /\ p.offered /\ Terminal /\ ~p.admitted', 3),
    "Pending": (r'Flow /\ p.test = "pending" /\ p.unresolved /\ Terminal /\ ~p.sealed', 3),
    "WrongBase": (r'Flow /\ p.test = "badBase" /\ p.admitted /\ Terminal /\ ~p.sealed', 4),
    "SealFailed": (r'Flow /\ p.test = "sync" /\ Terminal /\ ~p.sealed /\ ~p.summary', 5),
    "PostSeal": (r'Flow /\ p.test = "afterSeal" /\ p.sealed /\ Terminal /\ ~p.summary', 7),
    "Omitted": (r'Flow /\ p.test = "omitted" /\ p.sealed /\ Terminal /\ ~p.saved /\ p.calls = 1', 7),
    "NoProgress": (r'Flow /\ p.issue = "unfinished" /\ Terminal /\ ~p.finished /\ ~p.saved', 7),
    "Incomplete": (r'Flow /\ p.test = "missingCheck" /\ p.after /\ Terminal /\ ~p.verified /\ ~p.saved', 7),
    "MoreProblems": (r'Flow /\ p.fault = "extra" /\ p.finished /\ Terminal /\ ~p.publish', 7),
    "IntentLost": (r'Flow /\ p.fault = "intentSync" /\ p.unresolved /\ Terminal /\ ~p.swapped', 8),
    "FreshBeforeSwap": (r'Flow /\ p.fault = "lateRenew" /\ p.intent /\ Terminal /\ ~p.swapped', 9),
    "Raced": (r'Flow /\ p.fault = "race" /\ p.swapped /\ Terminal /\ p.unresolved', 9),
    "LostAck": (r'Flow /\ p.fault = "torn" /\ p.swapped /\ Terminal /\ ~p.saved /\ p.unresolved', 10),
    "Late": (r'Flow /\ p.fault = "lateCancel" /\ p.saved /\ p.lateStop /\ ~p.unresolved', 10),
    "Saved": (r'Flow /\ p.test = "ok" /\ p.saved /\ p.calls = 1 /\ ~p.verified', 10),
    "Unverified": (r'Flow /\ p.test = "claim" /\ p.summary /\ p.saved /\ ~p.verified', 10),
    "Later": (r'Flow /\ p.test = "second" /\ p.turn = 2 /\ p.saved /\ ~p.verified', 10),
    "Fallback": (r'Flow /\ p.test = "laterFinish" /\ p.calls = 2 /\ p.saved /\ ~p.verified', 10),
    "Checked": (r'Flow /\ p.test = "checked" /\ p.after /\ p.saved /\ p.deliveredVerified', 10),
    "CheckedLost": (r'Flow /\ p.verified /\ p.fault = "torn" /\ p.unresolved /\ ~p.deliveredVerified', 10),
    "CheckedLate": (r'Flow /\ p.verified /\ p.lateStop /\ p.saved /\ ~p.deliveredVerified', 10),
}

def inputs():
    source = MODEL.read_text(encoding="utf-8")
    config = CONFIG.read_text(encoding="utf-8")
    body, marker, end = source.rsplit("\n", 2)
    if set(marker) != {"="} or end:
        raise ValueError("Unexpected module terminator")
    cases = []
    for name, (site, change, rule, steps) in MUTANTS.items():
        if source.count(site) != 1 or site == change or rule not in config.split():
            raise ValueError(f"Invalid mutation {name} at {site!r}")
        cases.append(("mutations", name, source.replace(site, change), rule, steps))
    for name, (predicate, steps) in PROBES.items():
        rule = "Unreachable" + name
        witness = f"{body}\n{rule} == ~({predicate})\n{marker}\n"
        cases.append(("witnesses", name, witness, rule, steps))
    if len({text for _, _, text, _, _ in cases}) != len(cases):
        raise ValueError("Duplicate negative control or witness")
    return source, config, cases


def hashes():
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (MODEL, CONFIG, Path(__file__), HERE / "check.py", HERE / "audit.py",
                         HERE / "package-lock.json")}


def audit(data):
    _, _, cases = inputs()
    row = dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2], mutations={}, witnesses={})
    for group, name, _, rule, steps in cases:
        row[group][name] = dict(violated=rule, steps=steps)
    expected = dict(files=hashes(), engines={name: dict(row, version=v) for name, v in VERSIONS.items()})
    # Compare types too. A JSON float or boolean cannot substitute for an integer count.
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Incomplete or inconsistent guided edit evidence")
    return dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2],
                mutations=len(MUTANTS), witnesses=len(PROBES), engines=list(VERSIONS))


def counterexample(command, label, text, rule):
    try:
        return run(command, MODEL.stem, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
    except RuntimeError as exc:
        raise RuntimeError(f"{label} did not violate {rule}: {exc}") from exc


def checks(jar, report):
    source, config, cases = inputs()
    for name, command, version in list(engines(jar)):
        if name == "tlc":
            command.insert(1, "-XX:TieredStopAtLevel=1")
        row = report["engines"][name] = dict(version=version, mutations={}, witnesses={})

        def baseline(graph, row=row):
            if graph != GRAPH:
                raise ValueError(f"Graph size {graph} differs from {GRAPH}")
            row.update(generated=graph[0], states=graph[1], depth=graph[2])

        yield partial(run, command, MODEL.stem, source, config), baseline
        for group, label, text, rule, steps in cases:
            def collect(result, bucket=row[group], label=label, rule=rule, steps=steps):
                if result != dict(violated=rule, steps=steps):
                    raise ValueError(f"Unexpected trace for {label}: {result}")
                bucket[label] = result

            yield partial(counterexample, command, label, text, rule), collect


def read(path):
    with path.open("rb") as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise ValueError("Oversized report")
    return json.loads(raw, object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--tlc-jar", type=Path, help="Run pinned TLC and tla-ts")
    choice.add_argument("--audit", nargs="?", type=Path, const=REPORT, help="Check paired evidence")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--out", type=Path, help="Write evidence to a new file after both engines pass")
    args = parser.parse_args()
    if args.audit:
        if args.out:
            parser.error("Use --out only when running both engines")
        data = read(args.audit)
    else:
        data = dict(files=hashes(), engines={})
        schedule(checks(args.tlc_jar, data), args.jobs)
    summary = audit(data)
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

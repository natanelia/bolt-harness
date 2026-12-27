#!/usr/bin/env python3
"""Check the session learning protocol separately from historical release suites."""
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

MODEL = HERE / "Learning.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
GRAPH = (1912, 956, 14)  # generated, distinct, complete BFS depth

# Every control changes one site. Bind the exact property and shortest
# counterexample length, including the initial state, for independent BFS.
MUTANTS = {
    **{f"enable_{op}": ('enabled == op = "auto"', f'enabled == op \\in {{"auto","{op}"}}', "Switches", 2)
       for op in ("reset", "forget", "hook", "advice")},
    "ignore_off": ('before /\\ op # "off"', "before", "Switches", 2),
    "restart_off": ('op = "auto" \\/ op = "restart"', 'op = "auto"', "Switches", 2),
    **{f"keep_{op}": (r'kept |-> before /\ ~erase',
                      f'kept |-> before /\\ (~erase \\/ op = "{op}")', "Erase", 2)
       for op in ("off", "reset", "forget", "reject", "revise", "help", "permissions", "renew",
                  "revoke", "regrant", "account", "project", "model", "route", "schema", "policy")},
    "resurrect": (r'kept |-> before /\ ~erase', 'kept |-> ~erase', "Erase", 2),
    "hook_grant": ('elevated |-> FALSE', 'elevated |-> op = "hook"', "Generation", 2),
    "forget_drops_grant": ('oldGrant |-> ~generation', 'oldGrant |-> ~generation /\\ op # "forget"',
                           "Generation", 2),
    "stale_approval": ('oldGrant |-> ~generation', 'oldGrant |-> ~generation \\/ op = "renew"',
                       "Generation", 2),
    "reset_on_renew": ('prefix |-> ~clear', 'prefix |-> ~clear /\\ ~generation', "Prefix", 2),
    "prefix_crosses_accounts": ('prefix |-> ~clear', 'prefix |-> ~clear \\/ op = "account"', "Prefix", 2),
    "prefix_after_forget": ('prefix |-> ~clear', 'prefix |-> ~clear \\/ op = "forget"', "Prefix", 2),
    # A known zero is useful data. The missing-cache mutation additionally
    # covers partial coverage, e.g. one unknown out of four attempts.
    "omit_attempts": (r'a = d /\ r = d', 'r = d', "CompleteReports", 2),
    "partial_coverage": (r'r = d /\ c = d', r'r = d /\ c > 0', "CompleteReports", 2),
    "no_cache_data": (r'r = d /\ c = d', 'r = d', "CompleteReports", 2),
    "zero_input": (r'i > 0 /\ o > 0', 'o > 0', "CompleteReports", 2),
    "zero_output": (r'i > 0 /\ o > 0', 'i > 0', "CompleteReports", 2),
    "ignore_output": ('total |-> i+o', 'total |-> i', "Usage", 2),
    "ignore_cached": ('uncached |-> i+o-c', 'uncached |-> i+o', "Usage", 2),
    "drop_output_cost": ('uncached |-> i+o-c', 'uncached |-> i-c', "Usage", 2),
    "unknown_as_zero": ('ELSE Measure(d,0,0,0,0)', 'ELSE Measure(d,i,o,0,60)', "Usage", 2),
    **{f"train_{e}": ('valid == Clean(e)', f'valid == (Clean(e) \\/ e = "{e}")', "Receipt", 2)
       for e in ("notAnswered", "empty", "problems", "pending", "invalid", "edit", "repeated", "help",
                 "coached", "noInventory", "attempts", "lostUsage", "unknownCache")},
    "four_ranges": (r'n \in 1..3 /\ ExactRanges', r'n \in 1..4 /\ ExactRanges', "Ranges", 2),
    "empty_range": ('bytes > 0', 'bytes >= 0', "Ranges", 2),
    "excess_bytes": ('bytes <= 4096', 'bytes <= 4097', "Ranges", 2),
    "excess_lines": ('lines <= 100', 'lines <= 101', "Ranges", 2),
    **{f"range_{e}": (r'/\ ExactRanges(e,a)', f'/\\ (e = "{e}" \\/ ExactRanges(e,a))', "Ranges", 2)
       for e in ("oldSpan", "wrongCitation", "overlap", "extraLookup", "notRange")},
    **{f"search_{e}": (r'\/ ExactLiteral(e)', f'\\/ e = "{e}" \\/ ExactLiteral(e)', "Literal", 2)
       for e in ("notNamed", "secondName", "escaped", "invalidName", "longName", "differentLiteral",
                 "staleHit", "otherInputs", "perFile", "noHit", "twoHits", "selfOverlap",
                 "missingLine", "multiLine")},
    "line_replaces_search": ('qualify THEN a', 'qualify THEN "ranges"', "Literal", 2),
    "no_saving_possible": ('d >= 2', 'd >= 1', "Effort", 2),
    "too_many_decisions": ('d <= 1 + n', 'd <= 2 + n', "Effort", 2),
    "reject_boundary": ('bytes <= 4096', 'bytes < 4096', "Completeness", 2),
    "store_prose": ('raw |-> FALSE', 'raw |-> qualify', "Minimized", 2),
    "train_while_off": ('skip == e = "off"', 'skip == FALSE', "Scope", 2),
    **{f"borrow_{e}": ('CASE skip ->', f'CASE skip /\\ e # "{e}" ->', "Scope", 2)
       for e in ("prior", "queries", "session", "follow", "candidate", "fork", "manual",
                 "write", "live", "addons", "pins", "recipe")},
    **{f"revive_{e}": (r'e \in NotReady ->', f'e \\in NotReady /\\ e # "{e}" ->', "Scope", 2)
       for e in ("retired", "missing", "unfinishedRead", "unfinishedControl")},
    "thirty_minutes": ('t - 1 < LifetimeMs', 't - 1 <= LifetimeMs', "Expiry", 2),
    "clock_reversal": ('/\\ InTime(now) /\\ used', '/\\ (now = 0 \\/ InTime(now)) /\\ used', "Expiry", 2),
    "thirteenth_turn": ('used < 12', 'used <= 12', "Expiry", 2),
    "skip_free": ('retain THEN used+1', 'retain THEN used+Flag(~skip)', "Expiry", 2),
    "other_question": ('~retain \\/ e = "other"', '~retain', "Expiry", 2),
    "other_revision": ('e # "source" /\\ InTime', 'InTime', "Expiry", 2),
    "no_challenge": ('wins >= 3 ->', 'wins > 3 ->', "Selection", 2),
    "early_challenge": ('wins >= 3 ->', 'wins >= 2 ->', "Selection", 2),
    "self_grant": ('rights |-> "read"', 'rights |-> "full"', "FixedRights", 2),
    "buy_extra_turn": ('!.calls = Flag(paid)', '!.calls = 2*Flag(paid)', "FixedRights", 4),
    "old_literal": ('lookup = "search" THEN "goal"', 'lookup = "search" THEN "saved"', "OpeningRead", 3),
    "scoped_lookup": ('!.full = lookup = "search"', '!.full = FALSE', "OpeningRead", 3),
    "old_evidence": ('!.fresh = allowed', '!.fresh = FALSE', "OpeningRead", 3),
    **{f"open_after_{e}": ('allowed == e = "ok"', f'allowed == e \\in {{"ok","{e}"}}', "OpeningRead", 3)
       for e in ("revoke", "replace", "source", "account", "budget", "failedRead")},
    **{f"send_after_{e}": ('paid == e = "ok"', f'paid == e \\in {{"ok","{e}"}}', "Dispatch", 4)
       for e in ("revoke", "replace", "account", "policy", "source", "budget", "noIntent")},
    **{f"accept_{e}": (r'valid == e \in {"ok","different"}',
                       f'valid == e \\in {{"ok","different","{e}"}}', "ReplyGuard", 5)
       for e in ("revoke", "replace", "account", "source", "uncited", "staleRef", "lost")},
    "erase_unknown": ('!.pending = e = "lost"', '!.pending = FALSE', "ReplyGuard", 5),
    **{f"omit_{phase}_{e}": ('valid == e = "ok"', f'valid == e = "ok" \\/ ({gate} /\\ e = "{e}")',
                             prop, steps)
       for phase, gate, prop, steps in (("prepared", "first", "Precommit", 6),
                                        ("delivery", "~first", "Settlement", 7))
       for e in ("replace", "source", "account", "io")},
    "provisional": ('done == ~first /\\ valid', 'done == valid', "Precommit", 6),
    "answer_without_model": ('!.calls = Flag(paid)', '!.calls = 0', "Evidence", 7),
    "answer_without_evidence": ('step == IF valid THEN', 'step == IF valid \\/ e = "staleRef" THEN',
                                "Evidence", 7),
    "cached_answer": ('!.result = IF valid THEN e', '!.result = IF valid THEN "cached"', "Evidence", 7),
    "present_revoked": ('!.shown = e = "ok"', '!.shown = e # "policy"', "LateRevocation", 8),
    "ignore_policy": ('!.shown = e = "ok"', '!.shown = e \\in {"ok","policy"}', "LateRevocation", 8),
    "reuse_after_change": ('!.kept = done /\\ b.result = "ok"', '!.kept = done', "RetireOnChange", 7),
    "control_after_two": ('blind == b.wins >= 3', 'blind == b.wins >= 2', "Cadence", 5),
    "control_after_four": ('blind == b.wins >= 3', 'blind == b.wins >= 4', "Cadence", 6),
    "count_success_only": ('b.controls + Flag(blind)', 'b.controls + Flag(update)', "Cadence", 6),
    "keep_baseline": ('!.old = IF update THEN current', '!.old = IF update THEN b.old', "Baseline", 6),
    "replace_on_trial": ('update == pass /\\ blind', 'update == pass', "Baseline", 3),
    **{f"ignore_{e}": ('pass == agreed', f'pass == (agreed \\/ e = "{e}")', "Regression", 3)
       for e in ("different", "citation", "targets", "newSource", "interrupt", "newKind",
                 "unknownCache", "lostUsage", "pending", "repeated", "help")},
    "too_cheap_control": ('Learnable(2,current.decisions)', 'current.decisions <= 3', "Regression", 6),
    "too_costly_control": ('Learnable(2,current.decisions)', 'current.decisions >= 2', "Regression", 6),
    "extra_decision": ('current.decisions = 1', 'current.decisions <= 2', "Regression", 3),
    "equal_total": ('current.total < b.old.total', 'current.total <= b.old.total', "Regression", 7),
    "more_uncached": ('current.uncached <= b.old.uncached', 'current.uncached <= Initial.uncached',
                      "Regression", 7),
    "equal_uncached": ('current.uncached <= b.old.uncached', 'current.uncached < b.old.uncached',
                       "Regression", 7),
    "equal_bytes": ('current.bytes < b.old.bytes', 'current.bytes <= b.old.bytes', "Regression", 7),
    "credit_failure": ('saved == pass /\\ ~blind', 'saved == ~blind', "Credit", 3),
    "credit_control": ('saved == pass /\\ ~blind', 'saved == pass', "Credit", 6),
    "stale_savings": ('b.old.total-current.total', 'Initial.total-current.total', "Credit", 7),
    "double_count": ('b.old.decisions-1', 'b.old.decisions', "Credit", 3),
    "loop_after_failure": ('IF pass /\\ b.turns < 11', 'IF b.turns < 11', "Bound", 3),
    "loop_forever": ('IF pass /\\ b.turns < 11', 'IF pass', "Bound", 14),
    "reuse_hint": ('retained |-> present /\\ ~take', 'retained |-> present', "SingleUse", 2),
    "other_family": ('take == present /\\ later # "otherFamily"', 'take == present', "SingleUse", 2),
    "expired_hint": ('offer == take /\\ InTime(now)', 'offer == take', "SingleUse", 2),
    "teach_while_off": ('trained == origin \\notin {"off",', 'trained == origin \\notin {', "SingleUse", 2),
    "self_teach": ('origin \\notin {"priorHint",', 'origin \\notin {', "SingleUse", 2),
    "hint_after_reset": ('later \\notin {"reset",', 'later \\notin {', "SingleUse", 2),
    "ignore_room": ('hint == offer /\\ room', 'hint == offer', "CurrentOnly", 2),
    "use_old_span": ('hint THEN "current"', 'hint THEN "old"', "CurrentOnly", 2),
    "extra_call": ('extra |-> 0', 'extra |-> Flag(hint)', "CurrentOnly", 2),
}

# Prove positive and adverse paths are reachable without changing any action.
# Each probe asserts the complement. Its shortest trace is the witness.
PROBES = {
    "Enabled": (r'Cmd /\ ~b.before /\ b.op = "restart" /\ b.enabled /\ ~b.kept', 2),
    "Reenable": (r'Cmd /\ ~b.before /\ b.op = "auto" /\ b.enabled /\ ~b.kept', 2),
    "OffReset": (r'Cmd /\ ~b.before /\ b.op = "reset" /\ ~b.enabled /\ b.prefix', 2),
    "OffForget": (r'Cmd /\ b.op = "forget" /\ ~b.enabled /\ ~b.prefix /\ b.oldGrant', 2),
    "Renewal": (r'Cmd /\ b.before /\ b.op = "renew" /\ b.prefix /\ ~b.oldGrant /\ ~b.kept', 2),
    "NewAccount": (r'Cmd /\ b.before /\ b.op = "account" /\ ~b.prefix /\ ~b.kept', 2),
    "HookCannotEnable": (r'Cmd /\ b.op = "hook" /\ ~b.enabled /\ ~b.elevated', 2),
    "KnownZero": (r'b.kind = "reports" /\ b.known /\ b.hits = 0 /\ b.usage.uncached = 10', 2),
    "FullHit": (r'b.kind = "reports" /\ b.known /\ b.hits = 8 /\ b.usage.uncached = 2', 2),
    "PartialCache": (r'b.kind = "reports" /\ b.reports = 4 /\ b.cacheReports = 3 /\ ~b.known', 2),
    **{f"Ranges{n}": (f'Observation /\\ b.store = "ranges" /\\ b.n = {n} /\\ b.decisions = {n+1}', 2)
       for n in (1, 2, 3)},
    "NamedLiteral": (r'Observation /\ b.store = "search" /\ b.n = 1 /\ b.decisions = 2', 2),
    "Ambiguous": (r'Observation /\ b.fault = "selfOverlap" /\ ~Stored', 2),
    "ReversedRange": (r'Observation /\ b.fault = "reversed" /\ ~Stored', 2),
    "Twelfth": (r'Choice /\ b.turns = 12 /\ b.trial = "search"', 2),
    "TooOld": (r'Choice /\ b.event = "expired" /\ b.turns = 0 /\ b.trial = "observe"', 2),
    "Retired": (r'Choice /\ b.event = "unfinishedControl" /\ b.trial = "skip"', 2),
    "Different": (r'Choice /\ b.event = "other" /\ b.trial = "observe"', 2),
    "SessionSkip": (r'Choice /\ b.event = "session" /\ b.trial = "skip" /\ b.turns = 12', 2),
    "BlindSearch": (r'Choice /\ b.action = "search" /\ b.trial = "control"', 2),
    "NoRead": (r'Run /\ b.fault = "replace" /\ b.at = "open" /\ ~b.fresh /\ b.calls = 0', 3),
    "NoDispatch": (r'Run /\ b.fault = "budget" /\ b.at = "send" /\ b.fresh /\ b.calls = 0', 4),
    "LostResponse": (r'Run /\ Terminal /\ b.pending /\ b.calls = 1 /\ ~b.recorded', 5),
    "Prepared": (r'Run /\ b.fault = "account" /\ b.at = "prepare" /\ ~b.recorded', 6),
    "Withheld": (r'Run /\ b.fault = "source" /\ b.at = "sync" /\ ~b.recorded', 7),
    "LateStop": (r'Run /\ b.fault = "revoke" /\ b.at = "ui" /\ b.recorded /\ ~b.shown', 8),
    "CitedRanges": (r'Run /\ b.opened = "ranges" /\ b.shown /\ b.kept /\ b.calls = 1', 8),
    "SearchedAgain": (r'Run /\ b.full /\ b.query = "goal" /\ b.shown /\ b.kept /\ b.calls = 1', 8),
    "FreshDisagreement": (r'Run /\ b.shown /\ b.result = "different" /\ ~b.kept', 8),
    "Checked": (r'Loop /\ b.turns = 4 /\ b.controls = 1 /\ b.old = Control /\ b.tokens = 150', 6),
    "InterruptedControl": (r'Loop /\ b.controls = 1 /\ b.fault = "interrupt" /\ b.retired', 6),
    "PostControl": (r'Loop /\ b.turns = 5 /\ ~b.retired /\ b.decisions = 7 /\ b.tokens = 170', 7),
    "UncachedRise": (r'Loop /\ b.fault = "uncached" /\ b.retired /\ b.tokens = 150', 7),
    "MissingCoverage": (r'Loop /\ b.fault = "unknownCache" /\ b.retired /\ b.tokens = 0', 3),
    "NoCredit": (r'Loop /\ b.fault = "different" /\ b.retired /\ b.decisions = 0', 3),
    "ChallengeLimit": (r'Loop /\ b.turns = 12 /\ b.controls = 3 /\ b.decisions = 12 /\ b.tokens = 270', 14),
    "NewSource": (r'Signal /\ b.later = "newSource" /\ b.text = "current" /\ ~b.retained', 2),
    "OtherFamily": (r'Signal /\ b.later = "otherFamily" /\ b.retained /\ ~b.offer', 2),
    "NoRoom": (r'Signal /\ b.later = "tight" /\ b.offer /\ b.text = "none" /\ ~b.retained', 2),
    "SuppressCycle": (r'Signal /\ b.origin = "priorHint" /\ b.later = "plain" /\ ~b.offer', 2),
}

def variants(source, config):
    body, marker, end = source.rsplit("\n", 2)
    if set(marker) != {"="} or end:
        raise ValueError("Unexpected module terminator")
    for name, (site, change, invariant, steps) in MUTANTS.items():
        if source.count(site) != 1 or site == change or invariant not in config.split():
            raise ValueError(f"Invalid mutation {name} at {site!r}")
        yield "mutations", name, source.replace(site, change), invariant, steps
    for name, (predicate, steps) in PROBES.items():
        rule = "Unreachable" + name
        yield "witnesses", name, f"{body}\n{rule} == ~({predicate})\n{marker}\n", rule, steps


def inputs():
    source, config = (path.read_text(encoding="utf-8") for path in (MODEL, CONFIG))
    cases = list(variants(source, config))
    if len({text for _, _, text, _, _ in cases}) != len(cases):
        raise ValueError("Duplicate variant")
    return source, config, cases


def expected():
    _, _, cases = inputs()
    hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in (MODEL, CONFIG, Path(__file__), HERE / "check.py", HERE / "audit.py", HERE / "package-lock.json")}
    row = dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2], mutations={}, witnesses={})
    for group, name, _, rule, steps in cases:
        row[group][name] = dict(violated=rule, steps=steps)
    return dict(files=hashes, engines={name: dict(row, version=v) for name, v in VERSIONS.items()})


def audit(data):
    # Canonical JSON also distinguishes booleans and floats from integer counts.
    if json.dumps(data, sort_keys=True) != json.dumps(expected(), sort_keys=True):
        raise ValueError("Incomplete or inconsistent session learning evidence")
    return dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2],
                mutations=len(MUTANTS), witnesses=len(PROBES), engines=list(VERSIONS))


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

            probe = f"SPECIFICATION Spec\nINVARIANT {rule}\n"
            yield partial(run, command, MODEL.stem, text, probe, rule), collect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--tlc-jar", type=Path, help="Run both engines with pinned TLC and tla-ts")
    choice.add_argument("--audit", nargs="?", type=Path, const=REPORT, help="Check existing paired evidence")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--out", type=Path, help="Write evidence to a new file after both engines pass")
    args = parser.parse_args()
    if args.audit:
        if args.out:
            parser.error("Use --out only when running both engines")
        with args.audit.open("rb") as stream:
            raw = stream.read(262145)
        if len(raw) > 262144:
            raise ValueError("Oversized report")
        result = json.loads(raw, object_pairs_hook=unique)
    else:
        result = dict(files=expected()["files"], engines={})
        schedule(checks(args.tlc_jar, result), args.jobs)
    summary = audit(result)
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

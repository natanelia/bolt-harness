#!/usr/bin/env python3
"""Check the Trusted save protocol separately from historical release suites."""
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

MODEL = HERE / "TrustedSave.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
GRAPH = (8352, 2529, 7)  # generated, distinct, complete BFS depth

# One changed guard per model. Report the first violating state, counting
# the initial state as 1. A different failure or length is not a pass.
MUTANTS = {
    **{f"allow_{g}": (r"ok == g \in Eligible", f'ok == g \\in Eligible \\/ g = "{g}"', "Admitted", 2)
       for g in ("unfinished", "wrongGrant", "badGrade", "changedBase", "badSecond", "space", "indexLimit")},
    "release_early": ("!.locked = ok", "!.locked = FALSE", "Exclusive", 3),
    "skip_backup": (r"present == saved /\ e", "present == e", "PriorIntent", 3),
    "ignore_changed_base": ('{"base","revoked","create"}', '{"revoked","create"}', "NoEarlyWrite", 3),
    "ignore_revocation": ('{"base","revoked","create"}', '{"base","create"}', "NoEarlyWrite", 3),
    "short_intent": (r'barrier == present /\ e \notin {"short","sync"}',
                     r'barrier == present /\ e # "sync"', "NoEarlyWrite", 3),
    "unsynced_intent": (r'barrier == present /\ e \notin {"short","sync"}',
                        r'barrier == present /\ e # "short"', "NoEarlyWrite", 3),
    **{f"second_{fault}": (r"live == e \notin GrantsLost",
                           f'live == e \\notin GrantsLost \\/ (s.tried = 1 /\\ e = "{fault}")',
                           "NoStaleSwap", 5)
       for fault in ("revoke", "renew", "deny", "cancel")},
    "stale_preimage": (r'attempt == live /\ e # "preimage"', "attempt == live", "NoStaleSwap", 4),
    "lost_swap": ('{"race","crash"}', '{"race"}', "Prefix", 4),
    "displaced_file": ('{"race","crash"}', '{"crash"}', "Prefix", 4),
    "forget_prefix": ("ELSE s.confirmed]", "ELSE 0]", "Prefix", 5),
    "third_file": ("next == IF s.tried = 0", "next == IF s.tried # 2", "Bounded", 6),
    **{f"seal_after_{fault}": (r'pinned == e \notin {"replaced","neighbor","revision"}',
                                f'pinned == e \\notin {{"replaced","neighbor","revision"}} \\/ e = "{fault}"',
                                "FinalIdentity", 6)
       for fault in ("replaced", "neighbor", "revision")},
    "false_private": (r'absent == s.intent = "none" /\ s.done', r'absent == s.intent = "none" \/ s.done',
                      "Private", 3),
    "wrong_revision": ('pair == s.intent = "exact"', 'pair == s.intent # "none"', "BoundMarker", 3),
    "unrelated_receipt": (r's.done \in Installed /\ s.grade \in Eligible', r's.done \in Installed',
                          "BoundMarker", 3),
    "torn_done": (r'pair == s.intent = "exact" /\ s.done \in Installed',
                  r'pair == s.intent = "exact" /\ s.done # "none"', "BoundMarker", 3),
    "legacy_lost": ('ELSE IF pair THEN s.done', r'ELSE IF pair /\ s.done = "v2" THEN s.done',
                    "Recognized", 3),
    "forget_marker": ('!.at = s.tried,', '!.at = s.tried, !.intent = "none",', "Unsettled", 5),
    "no_pending_hold": (r'keep == blocked \/ s.backup', 'keep == s.backup', "Held", 3),
    "no_backup_hold": (r'keep == blocked \/ s.backup', 'keep == blocked', "BackupHold", 3),
    "no_marker_hold": (r's.edge = "backup" \/ host \in Installed', 's.edge = "backup"', "BackupHold", 3),
    "purge_held": ("!.ack = ~s.hold", "!.ack = TRUE", "Keep", 4),
    "use_pending": (r'ok == s.ready /\ status', 'ok == status', "Clear", 4),
    "repeat_save": ('fresh == op # "preview"', "fresh == TRUE", "ApplyOnce", 4),
    **{f"unchecked_{op}": (r'status == s.grade = "verified" \/ op',
                           f'status == s.grade = "verified" \\/ op = "{op}" \\/ op', "Explicit", 4)
       for op in ("preview", "export", "pair", "undo")},
    "private_target": (r'post == s.host \in Installed \/ s.op', 'post == s.op', "Location", 5),
    "skip_inverse": (r'base == ~post \/ e # "inverse"', "base == TRUE", "Reconstructed", 5),
    **{f"initial_{fault}": (r'e \notin {"policy","expired","revision","neighbor","mode","evidence"}',
                            f'(e = "{fault}" \\/ e \\notin {{"policy","expired","revision","neighbor","mode","evidence"}})',
                            "Reconstructed", 5)
       for fault in ("policy", "expired", "revision", "neighbor", "mode", "evidence")},
    "unpin_v2": (r'(post /\ s.host # "v2")', 'post', "Pinned", 5),
    **{f"late_{fault}": (r'commit == same /\ whole',
                         f'commit == (same /\\ whole) \\/ e = "{fault}"', "Reopened", 6)
       for fault in ("identity", "source", "marker", "receipt", "policy", "interrupt", "payload",
                     "destination", "missingSeal", "differentSeal", "backup")},
    "premature_ack": (r'!.ack = commit /\ e # "lost"', '!.ack = commit', "NoPhantom", 6),
    "promote_partial": ('THEN "integrity" ELSE s.grade', 'THEN "integrity" ELSE "verified"',
                        "NoUpgrade", 6),
    "promote_match": ('THEN "integrity" ELSE s.grade', 'THEN "verified" ELSE s.grade',
                      "NoUpgrade", 6),
    "rewrite_on_verify": ('THEN "match" ELSE "package"', 'THEN "package" ELSE "package"', "Output", 6),
    "index_before_swap": (r'{"short","sync"} /\ Originals(fault)', '{"short","sync"}', "NoEarlyWrite", 3),
    **{f"intent_{bad}": ('intent == s.intent = "exact"', f'intent == s.intent \\in {{"exact","{bad}"}}',
                          "Structure", 3)
       for bad in ("wrong", "badIndex", "torn", "none")},
    "wrong_kind": (r'intent == s.intent = "exact" /\ s.grade \in Eligible', 'intent == s.intent = "exact"',
                   "Structure", 3),
    **{f"accept_{tail}": (r'final == s.done \in {"none","torn"}', f'final == s.done \\in {{"none","torn","{tail}"}}',
                          "Structure", 3)
       for tail in ("badIdentity", "duplicate", "hash", "trailing")},
    **{f"time_{bad}": ('timed == s.timing = "ok"', f'timed == s.timing \\in {{"ok","{bad}"}}',
                        "Structure", 3)
       for bad in ("regression", "badTrace", "expired", "badStop")},
    "available_corruption": ("!.hold = keep", r"!.hold = keep /\ ~damaged", "Quarantined", 3),
    "torn_settlement": ('confirmed == s.done = "v2"', 'confirmed == s.done # "none"', "Torn", 3),
    "orphan_originals": (r"IF absent /\ ~recover", "IF absent", "Orphan", 3),
    **{f"unverified_{fault}": (r'confirmed == s.done = "v2" /\ s.backup /\ Originals(s.fault)',
                               f'confirmed == s.done = "v2" /\\ (s.fault = "{fault}" \\/ (s.backup /\\ Originals(s.fault)))',
                               "OriginalsRequired", 3)
       for fault in ("missing", "unsafe", "digest", "empty", "order", "unknown", "protected",
                     "oversize", "fileA", "fileB", "sideIntent", "sideDone")},
    "retain_unsynced": (r'validated == e # "syncFailure" /\ Originals(fault)', "validated == Originals(fault)",
                        "Withdrawal", 6),
    "ignore_late_original": (r'validated == e # "syncFailure" /\ Originals(fault)', 'validated == e # "syncFailure"',
                             "Withdrawal", 6),
    "suppress_stop": ("THEN s.timing ELSE s.grade", "THEN s.grade ELSE s.grade", "Stopped", 3),
    "lose_stop": (r'!.timing = IF e \in Late THEN e ELSE "ok"', '!.timing = "ok"', "Physical", 7),
    "export_late": (r"fresh /\ usable", "fresh", "ReviewOnly", 4),
}

PROBES = {
    "IneligibleSecond": (r's.local /\ s.grade = "badSecond" /\ s.pc = "stop" /\ ~s.armed', 2),
    "BusyReader": (r's.op = "reader" /\ s.confirmed = 1 /\ ~s.ack', 5),
    "ShortIntent": (r's.edge = "short" /\ s.host = "unavailable" /\ s.tried = 0', 4),
    "LostIntentSync": (r's.edge = "sync" /\ s.hold /\ s.tried = 0', 4),
    "PartialBackup": (r's.edge = "backup" /\ s.host = "pending" /\ s.hold', 4),
    **{f"Second_{fault}": (f's.edge = "{fault}" /\\ s.host = "pending" /\\ s.confirmed = 1 /\\ s.hold', 6)
       for fault in ("revoke", "renew", "cancel", "preimage", "race", "crash")},
    "ReplacedFirst": (r's.edge = "replaced" /\ s.confirmed = 2 /\ s.hold /\ s.host = "pending"', 7),
    "LostCompletion": (r's.edge = "lost" /\ s.host = "v2" /\ s.confirmed = 2 /\ s.ready', 7),
    "SavedUnchecked": (r's.local /\ s.grade = "partial" /\ s.host = "v2" /\ s.hold /\ s.ready', 7),
    "NoIntent": (r's.pc = "observed" /\ s.intent = "none" /\ s.done = "v2" /\ s.hold /\ ~s.backup', 3),
    "UncertainDone": (r's.pc = "observed" /\ s.intent = "exact" /\ s.done = "error" /\ s.hold', 3),
    "KeepPending": (r's.op = "forget" /\ s.host = "pending" /\ ~s.ack', 4),
    "MarkerHold": (r's.pc = "observed" /\ s.host = "v2" /\ ~s.backup /\ s.hold /\ s.ready', 3),
    "FreePrivate": (r's.op = "forget" /\ s.host = "private" /\ s.ack', 4),
    "Preview": (r's.op = "preview" /\ s.target = "base" /\ s.ack', 5),
    "RejectReplay": (r's.op = "preview" /\ s.host = "v2" /\ s.pc = "stop" /\ ~s.ack', 4),
    "LiveImpact": (r's.result = "impact" /\ s.host = "v2" /\ s.target = "candidate"', 5),
    "InitialReplaced": (r's.host = "v2" /\ s.initial = "identity" /\ s.pc = "stop" /\ ~s.ack', 5),
    "LegacyIdentity": (r's.host = "legacy" /\ s.initial = "identity" /\ s.result = "note" /\ s.ack', 6),
    "LegacyChanged": (r's.host = "legacy" /\ s.final = "identity" /\ s.op = "export" /\ ~s.ack', 6),
    "SavedPair": (r's.host = "v2" /\ s.op = "pair" /\ s.result = "package" /\ s.ack', 6),
    "ExternalUndo": (r's.host = "private" /\ s.target = "candidate" /\ s.op = "undo" /\ s.ack', 6),
    "UncheckedExport": (r's.host = "v2" /\ s.op = "explicit" /\ s.label = "partial" /\ s.ack', 6),
    "OnlyIntegrity": (r's.grade = "partial" /\ s.host = "v2" /\ s.label = "integrity" /\ s.ack', 6),
    "UnacknowledgedNote": (r's.result = "note" /\ s.final = "lost" /\ ~s.ack', 6),
    "UnacknowledgedSeal": (r's.result = "package" /\ s.final = "lost" /\ ~s.ack', 6),
    **{f"NoResult_{op}": (f's.host = "v2" /\\ s.op = "{op}" /\\ s.final = "interrupt" /\\ ~s.ack', 6)
       for op in ("note", "export", "verify")},
    **{f"ChangedMarker_{op}": (f's.host = "v2" /\\ s.op = "{op}" /\\ s.final = "marker" /\\ ~s.ack', 6)
       for op in ("note", "export", "verify")},
    "LowJournalSpace": (r's.local /\ s.grade = "space" /\ s.pc = "stop" /\ ~s.backup', 2),
    "LargeIndex": (r's.local /\ s.grade = "indexLimit" /\ s.pc = "stop" /\ ~s.backup', 2),
    "NoSwapOnBadList": (r's.edge = "changedList" /\ s.host = "pending" /\ s.tried = 0', 4),
    "TornSettlement": (r's.frames /\ s.intent = "exact" /\ s.done = "torn" /\ s.host = "pending"', 3),
    "OrphanedBackup": (r'~s.frames /\ s.intent = "none" /\ s.done = "none" /\ s.host = "pending" /\ s.backup', 3),
    "Quarantine": (r's.frames /\ s.done = "hash" /\ s.pc = "unavailable" /\ s.hold', 3),
    "CurrentSave": (r's.frames /\ s.host = "v2" /\ s.pc = "observed" /\ s.grade = "verified" /\ s.ready', 3),
    **{f"Invalid_{fault}": (f's.frames /\\ s.fault = "{fault}" /\\ s.done = "v2" /\\ s.host = "pending" /\\ s.timing = "ok"', 3)
       for fault in ("missing", "order", "fileA", "fileB", "sideIntent", "sideDone")},
    **{f"Withdraw_{fault}": (f's.edge = "{fault}" /\\ s.intent = "exact" /\\ s.done = "none" /\\ s.host = "pending"', 7)
       for fault in ("syncFailure", "changedOriginal", "mixedFormat")},
    **{f"Saved_{stop}": (f's.local /\\ s.edge = "{stop}" /\\ s.grade = "{stop}" /\\ s.host = "v2" /\\ s.ready', 7)
       for stop in ("cancelled", "deadline")},
    "CancelledReview": (r's.frames /\ s.op = "note" /\ s.label = "cancelled" /\ s.ack', 6),
    "NoLatePackage": (r's.frames /\ s.grade = "deadline" /\ s.op = "explicit" /\ s.pc = "stop" /\ ~s.ack', 4),
    **{f"ChangedOriginals_{op}": (f's.frames /\\ s.op = "{op}" /\\ s.final = "backup" /\\ ~s.ack', 6)
       for op in ("note", "export", "verify")},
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
        raise ValueError("Incomplete or inconsistent Trusted save evidence")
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

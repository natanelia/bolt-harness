#!/usr/bin/env python3
"""Check the conversation memory protocol separately from historical release suites."""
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

MODEL = HERE / "ChatMemory.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
GRAPH = (2202, 1264, 5)  # generated, distinct, complete BFS depth

# Require the intended invariant and shortest trace, including the initial
# state. Negative controls are separate from the reachable example probes.
MUTANTS = {
    # A second or third row with the same text is not an earlier change.
    "unchanged": ('eligible == Len(newer) > 0 /\\ old # newer', 'eligible == Len(newer) > 0', "Survivor", 3),
    "past_eof": ('!.line = i,', '!.line = i+1,', "Survivor", 3),
    "last_only": ('stop == changed \\/ i = Len(m.after)', 'stop == i = Len(m.after)', "Anchor", 4),
    "first_only": ('stop == changed \\/ i = Len(m.after)', 'stop == TRUE', "Anchor", 3),
    "pending": (r'e \notin {"pending","unsafeGoal"}', 'e # "unsafeGoal"', "Settled", 2),
    "unsafe_goal": (r'e \notin {"pending","unsafeGoal"}', 'e # "pending"', "Settled", 2),
    "long_goal": ('goal <= 4096', 'goal <= 4097', "Settled", 2),
    "save_after_stop": ('accepted == t \\in', 'accepted == t = "lateStop" \\/ t \\in', "Settled", 2),
    "unknown_line": ('/\\ e # "lineZero"', '', "Cited", 2),
    "live_path": ('valid /\\ t = "answer"', 'valid /\\ t \\in {"answer","liveAnswer"}', "Cited", 2),
    "too_long_path": ('path <= 256', 'path <= 257', "Cited", 2),
    "candidate_mismatch": ('e \\notin {"absent","mismatch"}', 'e # "absent"', "Installed", 2),
    "private_save": ('saved == valid /\\ t \\in Saved', 'saved == valid /\\ t \\in Saved \\cup {"private"}',
                     "Installed", 2),
    "empty_postimage": ('e \\notin {"emptyFile","unchanged"}', 'e # "unchanged"', "Installed", 2),
    "overlong_reply": ('bytes <= 768', 'bytes <= 769', "Short", 2),
    "omit_boundary": ('bytes <= 768', 'bytes < 768', "Short", 2),
    "unsafe_reply": ('/\\ e # "unsafeReply"', '', "Short", 2),
    "keep_handle": ('handle |-> FALSE', 'handle |-> cited', "NoHandles", 2),
    "append_failure": ('IF t = "failed" THEN q', 'IF FALSE THEN q', "Recent", 2),
    "third_turn": ('Len(dedup) = 2', 'Len(dedup) = 3', "Recent", 2),
    "drop_older": ('THEN Previous(q) ELSE q', 'THEN <<>> ELSE q', "Replace", 2),
    "duplicate": ('IF Repeat(q,Topic(t))', 'IF FALSE', "Replace", 2),
    "wrong_eviction": ('THEN Tail(dedup)', 'THEN Previous(dedup)', "Replace", 2),
    "replay_last_answer": ('omit == Repeat(m.turns,goal)', 'omit == FALSE', "Omission", 3),
    "drop_repeated_save": ('/\\ Last(m.turns) # "S"', '', "Omission", 3),
    "forget_referent": ('omit THEN Previous(m.turns)', 'omit THEN <<>>', "Omission", 3),
    **{f"allow_{e}": ('/\\ Fresh(i,flags[i])', f'/\\ (flags[i] = "{e}" \\/ Fresh(i,flags[i]))',
                      "OnlyCurrent", 2) for e in ("absent", "outside", "content", "chmod", "rename")},
    "trust_path_alone": ('previous |-> IF cited THEN visible', 'previous |-> IF cited THEN held',
                          "OnlyCurrent", 2),
    "live_manifest": ('other # "live" /\\ Fresh', 'Fresh', "OnlyCurrent", 2),
    "require_whole": ('other # "live" /\\ Fresh', 'exact /\\ Fresh', "Preserved", 2),
    "drop_on_read_only": ('other # "live" /\\ Fresh', 'other \\notin {"live","access"} /\\ Fresh',
                          "Preserved", 2),
    "lose_third": ('MaxHints == 3', 'MaxHints == 2', "Preserved", 2),
    "include_fourth": ('MaxHints == 3', 'MaxHints == 4', "Three", 2),
    "confuse_hint_types": ('cited == t = "answer"', 'cited == t = "save"', "Classified", 2),
    "unrelated_prose": ('reply |-> cited /\\ exact', 'reply |-> cited /\\ (exact \\/ other = "unrelated")',
                        "Whole", 2),
    "answer_after_downgrade": ('reply |-> cited /\\ exact', 'reply |-> cited /\\ (exact \\/ other = "access")',
                               "Whole", 2),
    "reuse_patch_prose": ('reply |-> cited /\\ exact', 'reply |-> exact', "Whole", 2),
    "peer_full": ('"revoked","peerFull"} -> 0', '"revoked"} -> 0', "Authority", 2),
    "revived_full": ('e \\in {"restart","peer"} -> 0', 'e = "peer" -> 0', "Authority", 2),
    "forget_revokes": ('~approved -> "none"', '~approved \\/ e = "forget" -> "none"', "Authority", 2),
    "same_generation": ('grant |-> generation', 'grant |-> IF e = old THEN 1 ELSE generation', "Authority", 2),
    "drop_visible_chat": ('carry == ~reset', 'carry == ~reset /\\ old = rights', "HistoryBound", 2),
    "peer_then_local": ('local # seen', '(local # seen /\\ e # "peerThenRead")', "HistoryBound", 2),
    "lost_boundary": ('local # seen', '(local # seen /\\ seen = 0)', "HistoryBound", 2),
    "forget_keeps_turns": ('projectTurn |-> carry', 'projectTurn |-> carry \\/ e = "forget"', "HistoryBound", 2),
    "live_after_read": ('rights = "full"\n', 'rights \\in {"full","read"}\n', "Downgrade", 2),
    "live_after_trusted": ('rights = "full"\n', 'rights \\in {"full","trusted"}\n', "Downgrade", 2),
    "old_live_after_forget": ('liveTurn |-> carry /\\ live', 'liveTurn |-> live', "Downgrade", 2),
    "no_opt_in": ('~reuse \\/ ~approved', '~approved', "Namespace", 2),
    "key_on_local_change": ('IF carry THEN 1 ELSE 2', 'IF carry /\\ local = generation THEN 1 ELSE 2',
                            "Namespace", 2),
    **{f"key_crosses_{e}": ('IF carry THEN 1 ELSE 2', f'IF carry \\/ e = "{e}" THEN 1 ELSE 2', "Namespace", 2)
       for e in ("forget", "account", "peer", "project", "tools", "restart")},
    "stale_source": ('q \\notin {"changedSource","changedGrant"}', 'q # "changedGrant"', "CurrentGrant", 3),
    "stale_grant": ('q \\notin {"changedSource","changedGrant"}', 'q # "changedSource"', "CurrentGrant", 3),
    "reuse_s1": ('q \\in {"read","edit"}', 'q \\in {"read","edit","guess"}', "FreshEvidence", 3),
    "no_evidence": ('!.answer = current /\\ handle', '!.answer = current', "FreshEvidence", 3),
    "new_grant_after_send": (r'handle == current /\ q \in {"read","edit"}',
                             r'handle == q = "lateGrant" \/ (current /\ q \in {"read","edit"})',
                             "FreshEvidence", 3),
    "restore_write": ('m.rights = "trusted"]', 'm.old = "full"]', "ReadOnly", 3),
}

PROBES = {
    "Trim": (r'Lines /\ Terminal /\ m.old = <<1,2,1>> /\ m.after = <<1,2>> /\ m.line = 2', 4),
    "AppendRow": (r'Lines /\ Terminal /\ m.old = <<1,2>> /\ m.after = <<1,2,2>> /\ m.line = 3', 5),
    "Middle": (r'Lines /\ Terminal /\ m.old = <<1,2,1>> /\ m.after = <<1,1,2>> /\ m.line = 2', 4),
    "Cleared": (r'Lines /\ Terminal /\ m.old = <<1>> /\ m.after = <<>> /\ m.line = 0', 2),
    "Private": (r'Retain /\ m.outcome = "private" /\ m.store /\ ~m.saved /\ ~m.cited', 2),
    "Unchecked": (r'Retain /\ m.outcome = "partialSave" /\ m.saved /\ ~m.reply', 2),
    "LongReply": (r'Retain /\ m.fault = "longReply" /\ m.cited /\ ~m.reply', 2),
    "LiveSummary": (r'Retain /\ m.outcome = "liveAnswer" /\ m.store /\ ~m.reply /\ ~m.cited', 2),
    "RepeatAnswer": (r'Window /\ Terminal /\ m.turns = <<"S","B">> /\ m.goal = "B" /\ m.prior = <<"S">>', 3),
    "RepeatSave": (r'Window /\ Terminal /\ m.goal = "A" /\ m.prior = <<"B","S">>', 3),
    "Replacement": (r'Window /\ m.before = <<"B","A">> /\ m.item = "S" /\ m.turns = <<"B","S">>', 2),
    "PartialSave": (r'Projected /\ m.flags = <<"content","chmod","same","same">> /\ m.installed = {3}', 2),
    "Rename": (r'Projected /\ m.flags[1] = "rename" /\ m.previous = {2,3} /\ ~m.reply', 2),
    "NoScope": (r'Projected /\ m.change = "live" /\ Visible = {} /\ ~m.reply', 2),
    "NewFile": (r'Projected /\ m.change = "unrelated" /\ m.previous = 1..3 /\ ~m.reply', 2),
    "WholeView": (r'Projected /\ m.reply /\ m.previous = 1..3', 2),
    "SaveInReadOnly": (r'Projected /\ m.change = "access" /\ m.installed = 1..3', 2),
    "Downgraded": (r'Bound /\ m.old = "full" /\ m.event = "read" /\ m.projectTurn /\ ~m.liveTurn /\ m.prefix = 1', 2),
    "SameFull": (r'Bound /\ m.old = "full" /\ m.event = "full" /\ m.liveTurn /\ m.prefix = 1', 2),
    "PeerRegrant": (r'Bound /\ m.old = "read" /\ m.event = "peer" /\ m.prefix = 2 /\ ~m.projectTurn', 2),
    "PeerFirst": (r'Bound /\ m.event = "peerThenRead" /\ m.grant = 3 /\ m.prefix = 2 /\ ~m.projectTurn', 2),
    "Forgot": (r'Bound /\ m.event = "forget" /\ m.grant = 1 /\ ~m.projectTurn /\ m.prefix = 2', 2),
    "NoPrefix": (r'Bound /\ m.event = "same" /\ m.projectTurn /\ m.prefix = 0', 2),
    "Reopened": (r'Bound /\ m.event = "restart" /\ m.old = "full" /\ m.grant = 0', 2),
    "Guessed": (r'Checked /\ m.query = "guess" /\ m.sent /\ ~m.answer', 3),
    "ReadAgain": (r'Checked /\ m.query = "read" /\ m.answer /\ m.newHandle', 3),
    "NoWrite": (r'Checked /\ m.query = "edit" /\ m.newHandle /\ ~m.edit', 3),
    "GrantChanged": (r'Checked /\ m.query = "changedGrant" /\ ~m.sent', 3),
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
        raise ValueError("Incomplete or inconsistent conversation memory evidence")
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

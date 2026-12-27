#!/usr/bin/env python3
"""Check the current permission protocol separately from historical release suites."""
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

MODEL = HERE / "ChatPermissions.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
GRAPH = (3768, 1138, 10)  # generated, distinct, complete BFS depth

# Each negative control changes one unique guard. Pin both the violated rule and
# the shortest trace length, including the initial state. Other errors fail.
MUTANTS = {
    **{f"accept_{key}": ("advance == save", f'advance == key = "{key}" \\/ save', "HumanChoice", 2)
       for key in ("cancel", "pasted", "changed", "managedFull", "failedSave", "hook")},
    "same_generation": (r'epoch == IF save \/ key', 'epoch == IF key', "NewGeneration", 2),
    "retain_revoked": ('key = "untrust" THEN "none"', 'key = "untrust" THEN p.saved', "Forgotten", 2),
    "retain_full": ('THEN epoch ELSE 0', 'THEN epoch ELSE p.token', "Downgraded", 2),
    "restart_grant": (r'ELSE IF reset \/ key', 'ELSE IF key', "SessionOnly", 2),
    "copy_peer": ('THEN 0 ELSE p.token', 'THEN 0 ELSE IF key = "peerFull" THEN epoch ELSE p.token',
                  "SessionOnly", 2),
    "disk_only": (r'(p.saved # "full" \/ p.token = p.epoch)', "TRUE", "SessionOnly", 3),
    "lose_ticket": ("!.ticket = IF reuse THEN p.epoch", "!.ticket = IF reuse THEN 0", "Bound", 3),
    "new_login": ("!.login = p.login", "!.login = IF save THEN 2 ELSE p.login", "SameChat", 2),
    "move_root": ("!.started = start", "!.started = start, !.folder = IF start THEN 2 ELSE 1",
                  "SameChat", 8),
    "new_instructions": ("!.instructions = 1", "!.instructions = IF live THEN 2 ELSE 1", "StablePrefix", 4),
    "new_schema": ("!.schema = 1", "!.schema = IF ask THEN 2 ELSE 1", "StablePrefix", 4),
    "warmup": ("THEN 0 ELSE p.requests", "THEN 0 ELSE p.requests + 1", "Calls", 2),
    "new_bill": ("THEN 0 ELSE p.input", "THEN 0 ELSE 0", "Usage", 2),
    "lost_hits": ("THEN 0 ELSE p.cached", "THEN 0 ELSE 0", "Usage", 2),
    "invent_hit": ("!.cached = p.cached]", "!.cached = p.cached + 3]", "Usage", 5),
    "widen_ask_projection": (r'writes == ~ask /\ p.grant', "writes == p.grant", "Projection", 4),
    "host_in_project": (r'!.command = writes /\ live', "!.command = writes", "Projection", 4),
    "old_permission": ("Current == p.saved = p.grant", "Current == TRUE", "Ready", 5),
    "regrant": (r'p.epoch = p.ticket /\ p.same', "p.same", "Ready", 5),
    "old_binding": (r'p.same /\ p.budget', "p.budget", "Ready", 5),
    "no_budget": (r'p.same /\ p.budget', "p.same", "Ready", 5),
    "stale_reply": (r'ok == Current /\ origin', "ok == origin", "Rechecked", 7),
    "external_read": (r'op = "external" /\ p.grant = "full"', 'op = "external"', "Scope", 6),
    "project_test_or_write": (r'op \in {"edit","test"} /\ p.grant = "trusted"', r'op \in {"edit","test"}', "Scope", 6),
    "host_on_ask": (r'op = "host" /\ p.grant = "full" /\ ~p.ask', r'op = "host" /\ p.grant = "full"',
                    "Scope", 6),
    "host_in_trusted": (r'op = "host" /\ p.grant = "full"', r'op = "host" /\ p.grant # "read"', "Scope", 6),
    "implicit_addon": ('scope == op = "read"', r'scope == op \in {"read","addon"}', "Scope", 6),
    "hook_dispatch": (r'origin # "hook" /\ scope', 'scope', "Advisory", 6),
    "hint_escalation": (r'origin # "hook" /\ scope',
                        r'origin # "hook" /\ (scope \/ origin = "assisted")', "Scope", 6),
    "extra_call": ("!.approved = ok", '!.approved = ok, !.requests = IF origin = "assisted" THEN p.requests + 1 ELSE p.requests',
                   "Calls", 6),
    "no_intent": (r'start == p.intent /\ Current', "start == Current", "Durable", 8),
    "stale_spawn": (r'start == p.intent /\ Current', "start == p.intent", "FreshSpawn", 9),
    "stale_handles": ("IF synced THEN 0 ELSE p.spans", "p.spans", "Expired", 8),
    "ignore_revocation": (r'(~observed \/ ~Current)', '~observed', "Interrupted", 10),
    "retry_lost": ("!.lost = lost", "!.lost = lost, !.requests = IF lost THEN p.requests + 1 ELSE p.requests",
                   "Calls", 9),
    "lost_ack": ("!.pending = lost", "!.pending = FALSE", "Uncertain", 9),
    "grade_by_claim": ("!.verified = pass", r"!.verified = pass \/ claim", "Independent", 7),
    "grade_by_exit": ('pass == p.op = "edit"', r'pass == p.op \in {"edit","host"}', "Independent", 9),
}

# Reachability checks catch vacuous safety, including a controller that refuses
# everything, a dead permission choice or missing late interleavings.
PROBES = {
    "AskRead": (r'p.pc = "done" /\ p.ask /\ p.op = "read" /\ p.grant = "read"', 7),
    "RestoredTrusted": (r'p.restart /\ p.verified /\ p.requests = 1', 7),
    "RestartFullDenied": (r'p.restart /\ p.saved = "full" /\ p.pc = "denied" /\ ~p.issued', 3),
    "PeerFullDenied": (r'p.key = "peerFull" /\ p.pc = "denied" /\ p.token = 1', 3),
    "Forgotten": (r'p.key = "untrust" /\ p.pc = "denied" /\ ~p.issued', 3),
    "RenewFull": (r'p.old = "full" /\ p.key = "full" /\ p.epoch = 2 /\ p.token = 2', 2),
    "DowngradeAndRead": (r'p.narrowed /\ p.grant = "read" /\ p.pc = "done" /\ p.cached = 5', 7),
    "DowngradeAndEdit": (r'p.narrowed /\ p.grant = "trusted" /\ p.verified', 7),
    "DeniedOutside": (r'p.narrowed /\ p.pc = "denied" /\ p.op = "external" /\ p.origin = "model"', 6),
    "DeniedCommand": (r'p.narrowed /\ p.pc = "denied" /\ p.op = "host" /\ p.origin = "assisted"', 6),
    "LiveAsk": (r'p.ask /\ p.op = "external" /\ p.pc = "done" /\ ~p.command', 7),
    "AskCannotRun": (r'p.pc = "denied" /\ p.live /\ p.ask /\ p.origin = "model" /\ p.op = "host"', 6),
    "NoAutomaticGrant": (r'p.pc = "denied" /\ p.key = "hook" /\ p.saved = "none"', 2),
    "NoAutomaticTool": (r'p.pc = "denied" /\ p.command /\ p.origin = "hook" /\ p.op = "host"', 6),
    "AssistedEdit": (r'p.verified /\ p.origin = "assisted" /\ ~p.claim', 7),
    "RejectClaim": (r'p.pc = "done" /\ p.op = "edit" /\ p.claim /\ ~p.verified', 7),
    "LateRevoke": (r'p.pc = "denied" /\ p.issued /\ p.race = "revoke" /\ ~p.approved', 7),
    "LateRegrant": (r'p.pc = "denied" /\ p.issued /\ p.race = "renew" /\ p.saved = p.grant /\ ~p.approved', 7),
    "AfterIntent": (r'p.pc = "denied" /\ p.intent /\ p.race = "downgrade" /\ ~p.started', 9),
    "Unsynced": (r'p.pc = "denied" /\ p.approved /\ p.op = "host" /\ ~p.intent /\ ~p.started', 8),
    "LiveSucceeded": (r'p.pc = "done" /\ p.started /\ p.claim /\ ~p.pending /\ ~p.verified', 9),
    "RunningDowngrade": (r'p.pc = "done" /\ p.started /\ p.pending /\ p.race = "downgrade"', 10),
    "RunningRegrant": (r'p.pc = "done" /\ p.started /\ p.pending /\ p.race = "renew"', 10),
    "LiveInterrupted": (r'p.pc = "done" /\ p.started /\ p.pending /\ p.lost /\ ~p.verified', 9),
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
              for path in (MODEL, CONFIG, Path(__file__), HERE / "check.py")}
    row = dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2], mutations={}, witnesses={})
    for group, name, _, rule, steps in cases:
        row[group][name] = dict(violated=rule, steps=steps)
    return dict(files=hashes, engines={name: dict(row, version=v) for name, v in VERSIONS.items()})


def audit(data):
    # Canonical JSON also distinguishes booleans and floats from integer counts.
    if json.dumps(data, sort_keys=True) != json.dumps(expected(), sort_keys=True):
        raise ValueError("Incomplete or inconsistent permission evidence")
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

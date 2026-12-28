#!/usr/bin/env python3
"""Exhaust the three finite cuts and check that both engines detect each deliberate change."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
FORMAL = HERE.parents[2]/"formal"
sys.path.insert(0, str(FORMAL))
from check import engines, run

MODEL = HERE/"LazyPeer.tla"
CONFIG = MODEL.with_suffix(".cfg")
CAPTURE = MODEL.with_suffix(".report.json")
GRAPH = (2619, 1384, 8)
MUTATIONS = {
    "skip_metadata": ('ready == initial = "ok"', r'ready == initial \in {"ok","metadata"}', "Profile"),
    "activate_on_choice": ("!.switched = TRUE", "!.switched = TRUE, !.python = TRUE", "ColdSwitch"),
    "any_pid": ('start == who = "owner"', r'start == who \in {"owner","otherPid"}', "Owned"),
    "any_uid": ('start == who = "owner"', r'start == who \in {"owner","otherUid"}', "Owned"),
    "skip_frame": ('accepted == request = "ok"', r'accepted == request \in {"ok","badTag"}', "Frame"),
    "skip_preload_digest": ('first == test # "badDigest"', 'first == TRUE', "Pinned"),
    "skip_backend_pin": ('test \\notin {"badRuntime","backendMismatch"}', 'test # "badRuntime"', "Pinned"),
    "reopen_name": ('target == p.fd', 'target == IF test = "renamed" THEN 2 ELSE p.fd', "Pinned"),
    "forget_failure": ("!.latched = ~accepted", "!.latched = FALSE", "Latched"),
    "implicit_retry": ("IF p.latched THEN @ ELSE @ + 1", "@ + 1", "OnlyOnce"),
    "late_inference": (r'accepted /\ test # "lateStop"', "accepted", "Stopped"),
    "remove_replaced": ('!.removed = path = "owned"', '!.removed = path # "interrupted"', "Cleanup"),
    "infer_on_choice": ('!.right = right, !.pc = "bind"', '!.right = right, !.calls = @ + 1, !.pc = "bind"', "NoRequest"),
    "flush_on_choice": ('!.right = right, !.pc = "bind"', '!.right = right, !.slot = FALSE, !.pc = "bind"', "NoRequest"),
    "filter_in_key": ("schema>> = Original", r'schema>> = Original /\ p.before = p.right', "Stable"),
    "ignore_owner": ('IF event = "newScope" THEN 2 ELSE 1', '1', "Stable"),
    "reuse_after_restart": ('IF event = "restart" THEN 2 ELSE 1', '1', "Stable"),
    "ignore_schema": ('IF event = "newSchema" THEN 2 ELSE 1', '1', "Stable"),
    "skip_expiry": (r'fresh == p.slot /\ same /\ event # "expired"', r'fresh == p.slot /\ same', "Eligible"),
    "assume_hit": (r'fresh /\ event # "disjoint"', 'fresh', "Eligible"),
    "save_on_lost_reply": (r'entered /\ event # "replyLost"', "entered", "Saved"),
    "infer_for_other_peer": ('IF entered THEN @ + 1 ELSE @', '@ + 1', "Quiet"),
    "narrow_unknown": (r'IF ~known \/ right \in', r'IF right \in', "Fallback"),
    "old_offer": ("Filter(right,view,known), op",
                  'Filter(IF right = "r" THEN old ELSE right,view,known), op', "Local"),
    "guest_before_open": (r'right = "s" /\ view # "empty" THEN', 'right = "s" THEN', "Local"),
    "spent_edits": (r'right = "s" /\ view = "editable" THEN', r'right = "s" /\ view # "empty" THEN', "Local"),
    "offer_as_grant": ('Allowed(p.right,p.view,op)', r'op \in p.menu', "Authority"),
    "revoked": ('ok == status = "current"', 'ok == status # "invalid"', "Authority"),
    "deny_all": ('!.dispatched = ok', '!.dispatched = FALSE', "Available"),
}
PROBES = {
    "ColdChoice": r'Cold /\ p.switched /\ p.pc = "idle" /\ ~p.python',
    "InterpreterOnly": r'Cold /\ p.python /\ p.frame = "badTag" /\ p.tries = 0',
    "OriginalFD": r'Cold /\ p.build = "renamed" /\ p.calls = 1',
    "LatchedRetry": r'Cold /\ p.build = "backendMismatch" /\ p.retry /\ p.tries = 1',
    "Cleanup": r'Cold /\ p.build = "lateStop" /\ p.removed /\ p.calls = 0',
    "Residue": r'Cold /\ p.close = "interrupted" /\ ~p.removed /\ p.calls = 1',
    "NarrowHit": r'Turn /\ p.before = "s" /\ p.right = "r" /\ p.reused /\ p.cause = "ok"',
    "WiderMiss": r'Turn /\ p.before = "r" /\ p.right = "s" /\ ~p.reused /\ p.opted /\ p.cause = "ok"',
    "NewSession": r'Turn /\ p.cause = "restart" /\ ~p.reused /\ p.newSlot',
    "Expired": r'Turn /\ p.cause = "expired" /\ p.same /\ ~p.reused /\ p.newSlot',
    "FailedReply": r'Turn /\ p.cause = "replyLost" /\ p.reused /\ ~p.newSlot',
    "AllowedGuest": r'Offer /\ p.right = "s" /\ p.known /\ p.op = "guest" /\ p.dispatched',
    "Draft": r'Offer /\ p.before = "r" /\ p.known /\ p.right = "s" /\ p.op = "edit" /\ p.dispatched',
    "DeniedHost": r'Offer /\ ~p.known /\ p.right = "r" /\ p.op = "host" /\ p.status = "current" /\ ~p.dispatched',
    "Revoked": r'Offer /\ p.right = "f" /\ p.op = "host" /\ p.status = "revoked" /\ ~p.dispatched',
}


def variants():
    code, cfg = MODEL.read_text(), CONFIG.read_text()
    invariants = set(cfg.split("INVARIANTS")[1].split("PROPERTY")[0].split())
    if set(MUTATIONS) & set(PROBES) or {v[2] for v in MUTATIONS.values()} != invariants:
        raise ValueError("Unexpected names or mutation coverage")
    for key, (old, new, rule) in MUTATIONS.items():
        if code.count(old) != 1 or old == new:
            raise ValueError("Changed mutation site " + key)
        yield key, code.replace(old, new), cfg, rule
    for key, expr in PROBES.items():
        rule = "Never" + key
        model = code[:code.rindex("\n===")] + "\n" + rule + " == ~(" + expr + ")\n====\n"
        yield key, model, cfg + "\nINVARIANT " + rule + "\n", rule


def check(jar):
    files = (MODEL, CONFIG, Path(__file__), FORMAL/"check.py")
    result = dict(files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}, engines={})
    tests = list(variants())
    for key, command, version in list(engines(jar)):
        if key == "tlc":
            command.insert(1, "-XX:TieredStopAtLevel=1")
        graph = run(command, MODEL.stem, MODEL.read_text(), CONFIG.read_text())
        if graph != GRAPH:
            raise ValueError(f"{key} checked a different graph {graph}")
        print(key, graph, flush=True)
        traces = {}
        for name, model, cfg, expected in tests:
            try:
                traces[name] = run(command, MODEL.stem, model, cfg, expected)
            except Exception as error:
                raise ValueError(f"{key} failed {name}") from error
        result["engines"][key] = dict(version=version, generated=graph[0], distinct=graph[1],
                                      depth=graph[2], traces=traces)
        print(key, len(MUTATIONS), "negative controls and", len(PROBES), "witnesses", flush=True)
    if result["engines"]["tlc"]["traces"] != result["engines"]["tla-ts"]["traces"]:
        raise ValueError("Checker disagreement")
    return (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, required=True)
    parser.add_argument("--record", type=Path, help="Create a new report instead of checking the archived one")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-lazy-check-") as temp:
        os.environ["TMPDIR"] = temp
        raw = check(args.tlc_jar)
    if args.record:
        with args.record.open("xb") as out:
            out.write(raw)
    elif raw != CAPTURE.read_bytes():
        raise SystemExit("Changed graph, version, trace or input")

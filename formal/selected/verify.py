#!/usr/bin/env python3
"""Exhaust the three selected-reference cuts with the pinned offline checkers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import check

BASE = "465020359aa7704d47baab37ea74a0ff70cc36f4"
MODEL = HERE / "Selected.tla"
CFG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPHS = {"shipped": (425, 325, 16), "post_journal": (419, 319, 16),
          "moved_guard": (433, 333, 16)}
MUTATIONS = {
    "bad_restore": (r"LET ok == Ticket /\ Fresh", "LET ok == Ticket", "NoFallback"),
    "lazy_parse": ('IF x.plan = "invalid"', "IF FALSE", "Parsed"),
    "skip_opening": (r'IF Ticket /\ Fresh THEN "first"', 'IF Ticket THEN "first"', "OpeningGate"),
    "cached_first": ("LET read == Ticket", "LET read == TRUE", "PerRead"),
    "cached_second": ("LET allowed == Ticket", "LET allowed == TRUE", "PerRead"),
    "letter_only": ("x.grant = 1", "x.grant # 0", "PerRead"),
    "stream_first": ("!.handles = IF read", "!.group = <<11>>, !.handles = IF read", "LocalOnly"),
    "skip_missing": ('IF present THEN "collect"', 'IF allowed THEN "collect"', "LocalOnly"),
    "guess_size": ("LET read == Ticket", 'LET read == Ticket /\\ x.plan # "wide"', "Attempts"),
    "short_range": ('exact == x.plan # "range"', 'exact == TRUE', "Limits"),
    "ignore_bytes": ("x.bytes <= 12", "TRUE", "Limits"),
    "charge_after_dedup": ("IF present THEN x.bytes", "IF add THEN x.bytes", "Limits"),
    "skip_capacity": ('x.plan # "capacity"', "TRUE", "Limits"),
    "open_disk": ("IF read THEN <<x.copy[1]>>", "IF read THEN <<x.host[1]>>", "Whole"),
    "double_alias": (r"add == present /\ index \notin x.handles", "add == present", "Whole"),
    "wrong_second": ("ELSE x.host[2]", "ELSE 11", "Whole"),
    "unscreened": ('project == enter /\\ x.plan # "screen"', "project == enter", "Projection"),
    "trim_second": ("IF project THEN x.group", "IF project THEN <<11>>", "Projection"),
    "ask_edits": ('!.editable = project /\\ x.plan # "ask"', '!.editable = project', "Projection"),
    "stale_prepare": (r"enter == Ticket /\ (MovedPrepare \/ Fresh)", "enter == Ticket", "PrepareGate"),
    "stale_intent": (r"commit == Ticket /\ Fresh", "commit == Ticket", "IntentGate"),
    "only_selected": (r"commit == Ticket /\ Fresh",
                      r"commit == Ticket /\ x.host[1] = 10 /\ x.host[2] = x.pin[2]", "IntentGate"),
    "ignore_revoke": (r"commit == Ticket /\ Fresh", "commit == Fresh", "IntentGate"),
    "send_before_intent": ('IF x.stopped THEN "end" ELSE "intent"',
                           'IF x.stopped THEN "end" ELSE "journal"', "Order"),
    "no_final_grant": ("proceed == Ticket", "proceed == ~x.stopped", "Authority"),
    "ignore_stop": ("proceed == Ticket", 'proceed == (x.grant = 1)', "Authority"),
    "stale_answer": (r"accept == Ticket /\ Fresh", "accept == Ticket", "CurrentAnswer"),
    "revoked_answer": (r"accept == Ticket /\ Fresh", "accept == Fresh", "CurrentAnswer"),
    "block_everything": ("proceed == Ticket", "proceed == FALSE", "Usable"),
    "same_letter": ('{"renew","narrow","external"} THEN 2', '{"narrow","external"} THEN 2', "NewGrant"),
    "carry_goal": ("IF prune THEN {} ELSE x.previous", "x.previous", "NoCarry"),
    "carry_draft": ("!.draft = ~prune", "!.draft = TRUE", "NoCarry"),
    "carry_handle": ("!.handles = {}, !.scope", "!.handles = x.handles, !.scope", "NoCarry"),
    "new_key_on_choice": ("IF clear THEN 2 ELSE x.scope", "IF prune THEN 2 ELSE x.scope", "Cache"),
    "retain_revoked_key": ('clear == event \\in {"external","forget"}', 'clear == event = "forget"', "Cache"),
    "rights_in_prefix": ("<<x.prefix,x.scope>>", "<<x.grant,x.scope>>", "Cache"),
    "warmup": ("!.boundary = event,", '!.boundary = event, !.ops = Append(x.ops,"local"),', "Quiet"),
}
PROBES = {
    "Both": r'End /\ x.plan = "pair" /\ x.fault = "none" /\ x.answered /\ x.sent = <<11,20>>',
    "Ask": r'End /\ x.plan = "ask" /\ x.answered /\ ~x.editable /\ x.sent = <<11,20>>',
    "Alias": r'End /\ x.plan = "alias" /\ x.sent = <<11>> /\ x.ops = Call',
    "AliasOver": r'End /\ x.plan = "aliasWide" /\ x.bytes = 14 /\ x.ops = ReadBoth /\ ~x.intent',
    "MissingSecond": r'End /\ x.plan = "missing" /\ x.staged = <<11>> /\ x.ops = ReadBoth /\ ~x.intent',
    "NoFirst": r'End /\ x.plan = "invalid" /\ x.ops = <<"restore">>',
    "RenewBetweenReads": r'End /\ x.fault = "renew" /\ x.at = "second" /\ x.ops = ReadA',
    "FreshB": r'End /\ x.fault = "editB" /\ x.at = "second" /\ x.sent = <<11,25>> /\ x.answered',
    "ReopenA": r'End /\ x.fault = "editA" /\ x.at = "second" /\ x.ops = ReadBoth /\ ~x.intent',
    "OneNamespace": r'End /\ x.boundary = "narrow" /\ x.nextView = {} /\ x.nextKey = <<1,1>>',
    "NewTicket": r'End /\ x.boundary = "renew" /\ x.nextView = {} /\ x.nextKey = <<1,1>>',
    "ResetAfterLoss": r'End /\ x.boundary = "external" /\ x.nextView = {} /\ x.nextKey = <<1,2>>',
}
for event in ("stop", "shrink", "revoke", "renew", "editB", "editC"):
    PROBES["Nonce" + event.title()] = (
        rf'End /\ x.at = "authorize" /\ x.fault = "{event}" /\ x.ops = Handshake /\ ~x.intent /\ x.sent = <<>>'
    )
BOTH = {
    "DuringSend": "AfterLastCheck",
    "GrantAtJournal": r'End /\ x.at = "journal" /\ x.fault = "renew" /\ x.intent /\ x.sent = <<>>',
    "StoppedAtJournal": r'End /\ x.at = "journal" /\ x.fault = "stop" /\ x.intent /\ x.sent = <<>>',
    "Available": r'End /\ x.plan = "pair" /\ x.fault = "none" /\ x.sent = <<11,20>> /\ x.answered',
}


def change(text, old, new):
    if text.count(old) != 1 or old == new:
        raise ValueError("Review changed mutation site " + old)
    return text.replace(old, new)


def variants(name):
    source, cfg = MODEL.read_text(), CFG.read_text()
    probes = dict(BOTH)
    if name == "shipped":
        controls = MUTATIONS
        probes.update(PROBES, DuringJournal="LateAtJournal")
        if set(cfg.split("INVARIANTS")[1].split("PROPERTY")[0].split()) != {row[2] for row in controls.values()}:
            raise ValueError("A safety rule lacks a mutation")
    else:
        source = change(source, "PostJournal == FALSE", "PostJournal == TRUE")
        cfg += "\nINVARIANT PostGuard\n"
        controls = {"remove_rescan": ("PostJournal == TRUE", "PostJournal == FALSE", "PostGuard")}
        if name == "moved_guard":
            source = change(source, "MovedPrepare == FALSE", "MovedPrepare == TRUE")
            cfg = change(cfg, "PrepareGate", "PrepareGrant EarlyRefusal")
            controls.update({
                "stale_prepared": (r"enter == Ticket /\ (MovedPrepare \/ Fresh)", "enter == TRUE", "PrepareGrant"),
                "early_body": (r"commit == Ticket /\ Fresh", "commit == Ticket", "EarlyRefusal"),
                "skip_unselected": (r"(~PostJournal \/ Fresh)",
                                    r"(x.host[1] = 10 /\ (x.pin[2] = 0 \/ x.host[2] = x.pin[2]))", "PostGuard"),
                "skip_grant": MUTATIONS["no_final_grant"],
                "ignore_stop": MUTATIONS["ignore_stop"],
            })
            for event in ("editA", "editB", "editC"):
                probes["Earlier" + event[-1]] = (
                    rf'End /\ x.at = "prepare" /\ x.fault = "{event}" /\ x.prompt # <<>> '
                    r'/\ x.ops = Handshake /\ ~x.intent /\ x.sent = <<>>'
                )
        for event in ("editA", "editB", "editC"):
            probes["Blocked" + event[-1]] = (
                rf'End /\ x.at = "journal" /\ x.fault = "{event}" /\ x.intent /\ x.ops = Call /\ x.sent = <<>>'
            )
    yield "graph", source, cfg, None
    for label, (old, new, rule) in controls.items():
        yield label, change(source, old, new), f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule
    for label, expr in probes.items():
        rule = "Never" + label
        text = source[:source.rindex("\n===")] + f"\n{rule} == ~({expr})\n====\n"
        yield label, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule


def bindings():
    hashes = {str(p.relative_to(ROOT)): check.sha(p) for p in (MODEL, CFG, HERE/"verify.py", HERE.parent/"check.py")}
    for name in ("src/chat/mentions.rs", "src/agent/sandbox.rs", "src/agent.rs", "src/chat/memory.rs",
                 "src/sandbox.rs", "src/store/trust.rs", "src/provider/local.rs", "src/provider/local/unix.rs",
                 "crates/bolt-core/src/projection.rs", "scripts/check_sandbox_refs.py"):
        body = subprocess.check_output(["git", "show", f"{BASE}:{name}"], timeout=5, cwd=ROOT,
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
        hashes[name] = hashlib.sha256(body).hexdigest()
    return hashes


def bounded_engines(jar):
    for engine, command, version in list(check.engines(jar)):
        # Keep the small finite checks single-worker and offline.
        if engine == "tlc":
            command[command.index("-Xmx512m")] = "-Xmx128m"
            command.insert(1, "-XX:TieredStopAtLevel=1")
        else:
            command[command.index("--max-old-space-size=768")] = "--max-old-space-size=160"
        yield engine, command, version


def suite(jar, replay):
    record = dict(revision=BASE, hashes=bindings(), engines={})
    for engine, command, version in bounded_engines(jar):
        row = record["engines"][engine] = dict(version=version, variants={})
        for name, expected in GRAPHS.items():
            results = row["variants"][name] = {}
            for label, source, cfg, violation in variants(name):
                if replay and label != replay:
                    continue
                try:
                    found = check.run(command, MODEL.stem, source, cfg, violation)
                except Exception as error:
                    raise RuntimeError(f"{engine} {name} failed {label}") from error
                if label == "graph":
                    if found != expected:
                        raise ValueError(f"{name} graph drifted to {found}")
                    found = dict(generated=found[0], distinct=found[1], depth=found[2])
                results[label] = found
            if results:
                print(engine, name, results if replay else len(results), flush=True)
        if not any(row["variants"].values()):
            raise ValueError("Unknown replay")
    if record["engines"]["tlc"]["variants"] != record["engines"]["tla-ts"]["variants"]:
        raise ValueError("Checker disagreement")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--record", type=Path)
    group.add_argument("--replay")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bh-selected-") as temp:
        os.environ["TMPDIR"] = temp
        record = suite(args.tlc_jar, args.replay)
    raw = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(raw)
    elif not args.replay and REPORT.read_bytes() != raw:
        raise SystemExit("Changed evidence")
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    print("Maximum child RSS (Linux KiB)", peak)


if __name__ == "__main__":
    main()

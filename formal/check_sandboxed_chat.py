#!/usr/bin/env python3
"""Recheck Sandboxed chat, replay a single control or audit paired offline evidence."""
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

MODEL = HERE / "SandboxedChat.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (2634, 1376, 13)
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
# Shortest depth of an interrupt followed by its corresponding dispatch.
GATES = dict(readA=4, readB=5, project=6, edit=7, stage=8, launch=9,
             collect=10, followup=9, finish=10, export=11)


def omit(prefix, names, rule, depth):
    """Remove exactly one refusal from an identified argument guard."""
    names = names.split()

    def guard(values):
        return prefix + " {" + ",".join(f'"{x}"' for x in values) + "}"

    return {f"allow_{name}": (guard(names), guard([x for x in names if x != name]), rule, depth)
            for name in names}


FRESH = r'''p.right = "s" /\ p.epoch = 1 /\ Session(p.right,p.epoch,p.token)
         /\ p.root = 1 /\ p.account = 1 /\ p.policy = 1 /\ p.budget /\ p.inputs'''
MUTANTS = {
    **{f"accept_{key}": (r"key \notin Reject", f'(key \\notin Reject \\/ key = "{key}")', "Human", 2)
       for key in ("hook", "paste", "managed", "stalePrompt", "failedSave")},
    "old_epoch": (r'epoch == IF user \/ key', "epoch == IF key", "Generation", 2),
    "s_from_disk": (r"right \notin Outside", 'right # "f"', "Ephemeral", 2),
    "f_from_disk": (r"right \notin Outside", 'right # "s"', "Ephemeral", 2),
    "same_letter": ("epoch = token", "token > 0", "Ephemeral", 2),
    **{f"inherit_{key}": ('{"keep","renew"}', '{"keep","renew","' + key + '"}', "Ephemeral", 2)
       for key in ("restart", "otherTerminal")},
    **omit(r"ELSE IF key \in", "revoke root account policy", "Binding", 2),
    "persist_nothing": ("active == key", 'active == key # "restart" /\\ key', "Persist", 2),
    "discard_cache": ("IF carry THEN 1", "IF FALSE THEN 1", "Identity", 2),
    **{f"change_{key}": (f"{key} |-> 1,", f"{key} |-> 2,", "Identity", 2)
       for key in ("login", "folder", "prefix", "schema")},
    "warmup": ("calls |-> 2", "calls |-> 3", "Accounting", 2),
    "reset_usage": ("input |-> 11", "input |-> 0", "Accounting", 2),
    "fake_hit": ("cached |-> 5", "cached |-> 11", "Accounting", 2),
    "bridge_revocation": (r"carry == key \notin Lost", 'carry == key # "restart"', "Rotate", 2),
    "retain_external": (r"old \in Outside /\ key \notin Rights", r"old \in Outside", "Prune", 2),
    "same_user_again": (r"old \in Outside /\ key \notin Rights", r"old \in Outside /\ saved = old",
                        "Prune", 2),
    "resurrect_handle": ("handles |-> 0", "handles |-> 1", "Prune", 2),
    "external_addon": ('THEN {"target"}', 'THEN {"target","addon"}', "Lookup", 2),
    "cross_project": ('ELSE {"addon"}', 'ELSE {"addon","target"}', "Lookup", 2),
    "weaken_ask": ("IF ask THEN {}", "IF FALSE THEN {}", "Narrow", 2),
    "write_readonly": ('[] OTHER -> {})', '[] OTHER -> {"edit"})', "Authority", 2),
    "lose_trusted": ('-> {"edit","test","save"}', '-> {"edit","test"}', "Authority", 2),
    "lose_full": ('-> {"host"}', '-> {}', "Authority", 2),
    **{f"give_s_{op}": ('-> {"overlay","guest"}', '-> {"overlay","guest","' + op + '"}', "Authority", 2)
       for op in ("host", "network", "diskScan", "save", "autoExport", "install")},
    **{f"skip_{gate}": (FRESH, f'p.pc = "{gate}" \\/ ({FRESH})', "Recheck", steps)
       for gate, steps in GATES.items()},
    "ignore_revocation": ('Fresh == p.right = "s"', "Fresh == TRUE", "Recheck", 6),
    "ignore_renewal": (r"p.epoch = 1 /\ Session(p.right,p.epoch,p.token)", "p.token = 1", "Recheck", 4),
    "ignore_restart": ("Session(p.right,p.epoch,p.token)", "TRUE", "Recheck", 4),
    **{f"ignore_{key}": (f"p.{key} = 1", "TRUE", "Recheck", 4)
       for key in ("root", "account", "policy")},
    "ignore_limit": (r"/\ p.budget", "", "Recheck", 4),
    "ignore_inputs": (r"/\ p.inputs", "", "Recheck", 5),
    "load_anyway": (r"IF ok /\ first THEN", "IF first THEN", "Withheld", 3),
    "send_anyway": ("IF ok THEN p.sent+1", "IF TRUE THEN p.sent+1", "Withheld", 5),
    "edit_anyway": (r"write == ok /\ arg", "write == arg", "Withheld", 6),
    "run_anyway": ("!.ran = ok", "!.ran = TRUE", "Withheld", 9),
    "consume_anyway": ('IF ok THEN outcome ELSE "none"', "outcome", "Withheld", 9),
    "deliver_anyway": ('IF ok THEN label ELSE "none"', "label", "Withheld", 10),
    **omit(r"arg \notin", "untargeted unsupported link secret pathPolicy tooLarge", "Targeted", 3),
    **omit(r"arg \notin", "addon priorTask sensitive outsideScope", "Screened", 5),
    "forget_followup": (r'Fresh /\ arg \notin', r'(Fresh /\ p.pc = "followup") \/ arg \notin',
                        "Screened", 8),
    **omit(r"arg \notin", "otherTask unloaded revision", "Exact", 6),
    **omit(r"arg \notin", "old ambiguous untyped", "Exact", 6),
    **omit(r"arg \notin", "secondStale collision", "Exact", 6),
    "partial_batch": ("IF write THEN 2", r'IF write \/ arg = "secondStale" THEN 2', "Atomic", 6),
    "omit_b": ("IF both THEN 9 ELSE p.b", "p.b", "Atomic", 6),
    "edit_neighbor": (r'both == write /\ arg # "firstOnly"', "both == write", "Atomic", 6),
    **omit(r"arg \notin", "host network missingGuest untrustedImage mount", "Offline", 7),
    **omit(r"arg \notin", "extraFile oldCopy", "Offline", 7),
    "online": ("!.network = FALSE", "!.network = ok", "Offline", 8),
    "stale_image": ("<<p.a,p.b>>", "<<1,p.b>>", "Copies", 8),
    "partial_image": ("<<p.a,p.b>>", "<<p.a>>", "Copies", 8),
    "write_through": ("!.host = p.host", "!.host = <<2,8>>", "Private", 6),
    "autosave": ("!.saved = FALSE", "!.saved = p.edited", "Private", 9),
    "install_grant": ("!.install = FALSE", "!.install = ok", "Private", 10),
    "keep_scratch": ("!.scratch = 0", "!.scratch = p.scratch", "Disposable", 9),
    "import_command_edit": ("!.a = p.a,", "!.a = p.scratch,", "Disposable", 9),
    "forget_pending": ("!.pending = ~known", "!.pending = FALSE", "LostReply", 9),
    "skip_reprojection": ("IF ok THEN p.sent+1", 'IF ok /\\ p.pc = "project" THEN p.sent+1', "Drained", 9),
    "accept_prose": ("label == IF changed", 'label == IF claim THEN "verified" ELSE IF changed', "Unverified", 9),
    "accept_exit": ("label == IF changed", 'label == IF p.reply = "ok" THEN "verified" ELSE IF changed',
                    "Unverified", 11),
    "ignore_edit": (r"changed == p.edited \/ p.ran", "changed == p.ran", "Unverified", 9),
    "ignore_run": (r"changed == p.edited \/ p.ran", "changed == p.edited", "Unverified", 11),
    **omit(r"request \notin", "none model auto apply cancel", "Deliberate", 10),
    **omit(r"request \notin", "oldDiff destination", "Deliberate", 10),
    "active_package": ('IF ok THEN "inert"', 'IF ok THEN "installer"', "Deliberate", 10),
    "never_export": ('IF ok THEN "inert"', 'IF FALSE THEN "inert"', "Complete", 11),
    "adopt_private": ("!.a = 0,", "!.a = p.a,", "Archived", 11),
    "keep_ticket": ("!.token = IF key", "!.token = IF FALSE /\\ key", "Archived", 11),
    "install_after_switch": ("!.saved = p.saved", '!.saved = key = "y"', "Private", 11),
}

WITNESSES = {
    **{f"Switch{prior.upper()}{to.upper()}":
       (f'Choice /\\ p.old = "{prior}" /\\ p.key = "{to}" /\\ p.active /\\ p.cache = 1 /\\ ~p.external', 2)
       for prior, to in ("sr", "sy", "sf", "fs", "ys")},
    "Reselected": (r'Choice /\ p.old = "s" /\ p.key = "s" /\ p.cache = 1 /\ ~p.external /\ p.token = 2', 2),
    "KeptSandbox": (r'Choice /\ p.old = "s" /\ p.key = "keep" /\ p.active /\ p.external', 2),
    "RestartBlocked": (r'Choice /\ p.old = "s" /\ p.key = "restart" /\ ~p.active /\ p.cache = 0', 2),
    "PeerBlocked": (r'Choice /\ p.old = "s" /\ p.key = "otherTerminal" /\ ~p.active', 2),
    "Renewed": (r'Choice /\ p.old = "s" /\ p.key = "renew" /\ ~p.active /\ p.token # p.epoch', 2),
    "AskSandbox": (r'Route /\ p.right = "s" /\ p.ask /\ p.op = "target" /\ p.permitted', 2),
    "TrustedSave": (r'Route /\ p.right = "y" /\ p.op = "save" /\ p.permitted', 2),
    "FullHost": (r'Route /\ p.right = "f" /\ p.op = "host" /\ p.permitted', 2),
    **{f"RenewAt_{gate}":
       (f'Task /\\ p.at = "{gate}" /\\ p.race = "renew" /\\ p.last = "denied" /\\ Terminal', steps)
       for gate, steps in GATES.items()},
    "TwoFolders": (r'Task /\ p.pc = "project" /\ p.a = 1 /\ p.b = 8', 4),
    "BadSecond": (r'Task /\ p.fault = "secondStale" /\ Terminal /\ p.a = 1 /\ p.b = 8', 6),
    "UnchangedNeighbor": (r'Task /\ p.edited /\ p.ran /\ p.image = <<2,8>>', 8),
    "ChangedInput": (r'Task /\ p.both /\ p.race = "source" /\ p.at = "launch" /\ Terminal /\ ~p.ran', 9),
    "OfflineOnly": (r'Task /\ p.fault = "missingGuest" /\ Terminal /\ ~p.ran', 7),
    "Scratch": (r'Task /\ p.ran /\ p.scratch = 3 /\ p.a = 2 /\ p.host = <<1,8>>', 8),
    "Lost": (r'Task /\ p.pending /\ p.fault = "lost" /\ Terminal', 9),
    "Read": (r'Task /\ p.grade = "answered" /\ ~p.edited /\ ~p.ran /\ Terminal', 9),
    "Private": (r'Task /\ p.edited /\ ~p.ran /\ p.grade = "unverified" /\ p.requested = "none" /\ Terminal', 11),
    "RefusedModel": (r'Task /\ p.requested = "model" /\ p.export = "none" /\ Terminal', 10),
    "RunOnly": (r'Task /\ p.ran /\ ~p.edited /\ p.grade = "unverified" /\ Terminal', 11),
    "ClaimAndSuccess": (r'Task /\ p.claim /\ p.reply = "ok" /\ p.grade = "unverified" /\ p.export = "inert"', 12),
    "Failed": (r'Task /\ p.reply = "failed" /\ p.grade = "unverified" /\ p.export = "inert"', 12),
    "TwoEditsToTrusted": (r'Task /\ p.image = <<2,9>> /\ p.reply = "ok" /\ p.export = "inert"'
                          r' /\ p.next = "y" /\ ~p.saved /\ Terminal', 13),
    "ToFullNoExport": (r'Task /\ p.both /\ p.next = "f" /\ p.export = "none" /\ ~p.install /\ Terminal', 11),
    "StaleExport": (r'Task /\ p.reply = "ok" /\ p.race = "root" /\ p.at = "export" /\ Terminal /\ ~p.install', 13),
}


def inputs():
    source, config = (path.read_text(encoding="utf-8") for path in (MODEL, CONFIG))
    body, marker, end = source.rsplit("\n", 2)
    if set(marker) != {"="} or end:
        raise ValueError("Unexpected module terminator")
    cases = {}
    for label, (site, change, rule, steps) in MUTANTS.items():
        if source.count(site) != 1 or site == change or rule not in config.split():
            raise ValueError(f"Invalid mutation {label} at {site!r}")
        cases[label] = ("mutations", source.replace(site, change), rule, steps)
    for label, (predicate, steps) in WITNESSES.items():
        rule = "Unreachable" + label
        text = f"{body}\n{rule} == ~({predicate})\n{marker}\n"
        cases[label] = ("witnesses", text, rule, steps)
    if len({text for _, text, _, _ in cases.values()}) != len(MUTANTS) + len(WITNESSES):
        raise ValueError("Duplicate variant")
    return source, config, cases


def hashes():
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (MODEL, CONFIG, Path(__file__), HERE / "check.py",
                         HERE / "audit.py", HERE / "package-lock.json")}


def audit(data):
    _, _, cases = inputs()
    row = dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2], mutations={}, witnesses={})
    for label, (group, _, rule, steps) in cases.items():
        row[group][label] = dict(violated=rule, steps=steps)
    expected = dict(files=hashes(), engines={name: dict(row, version=v) for name, v in VERSIONS.items()})
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Incomplete or inconsistent Sandboxed chat evidence")
    return dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2], mutations=len(MUTANTS),
                witnesses=len(WITNESSES), engines=list(VERSIONS))


def counterexample(command, label, source, rule):
    try:
        return run(command, MODEL.stem, source, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
    except RuntimeError as exc:
        raise RuntimeError(f"Unexpected checker outcome for {label} ({rule}): {exc}") from exc


def checks(jar, report, replay):
    source, config, cases = inputs()
    for name, command, version in list(engines(jar)):
        if name == "tlc":
            command.insert(1, "-XX:TieredStopAtLevel=1")
        row = report["engines"][name] = dict(version=version, mutations={}, witnesses={})

        def baseline(graph, row=row):
            if graph != GRAPH:
                raise ValueError(f"Graph size {graph} differs from {GRAPH}")
            row.update(generated=graph[0], states=graph[1], depth=graph[2])

        if not replay:
            yield partial(run, command, MODEL.stem, source, config), baseline
        for label, (group, text, rule, steps) in cases.items():
            if replay and label != replay:
                continue

            def collect(value, bucket=row[group], label=label, rule=rule, steps=steps):
                if value != dict(violated=rule, steps=steps):
                    raise ValueError(f"Unexpected trace for {label}: {value}")
                bucket[label] = value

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
    parser.add_argument("--out", type=Path, help="New evidence path after a complete pass")
    parser.add_argument("--replay", metavar="NAME", help="Run just this mutation or witness on both engines")
    args = parser.parse_args()
    if args.replay is not None:
        if not args.tlc_jar or args.out or args.replay not in MUTANTS.keys() | WITNESSES.keys():
            parser.error("Use --replay with a known control name, --tlc-jar and no --out")
    if args.audit:
        if args.out:
            parser.error("Use --out only when running both engines")
        data = read(args.audit)
    else:
        data = dict(files=hashes(), engines={})
        schedule(checks(args.tlc_jar, data, args.replay), args.jobs)
        if args.replay:
            group = "mutations" if args.replay in MUTANTS else "witnesses"
            results = {name: data["engines"][name][group][args.replay] for name in VERSIONS}
            print(json.dumps({"replay": args.replay, "engines": results}, indent=2))
            return
    summary = audit(data)
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

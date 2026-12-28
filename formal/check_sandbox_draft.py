#!/usr/bin/env python3
"""Bounded continuity check for a Sandboxed task ID and report digest."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check import engines, run
from check_sandboxed_chat import VERSIONS, omit, read

MODEL = HERE / "SandboxDraft.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
GRAPH = (401, 238, 18)
MUTANTS = {
    "install_on_trust": ("!.install = FALSE", '!.install = key = "y"', "Host", 2),
    **omit(r"leave == key \in", "base r y s f restart forget", "Released", 2),
    "base_resets_cache": ('{"restart","forget"} THEN 0', '{"restart","forget","base"} THEN 0', "BaseOnly", 2),
    "base_revokes": ('"f","restart"} THEN 0', '"f","restart","base"} THEN 0', "BaseOnly", 2),
    "base_erases_child": ("!.install = FALSE", '!.history = IF key = "base" THEN <<Original>> ELSE p.history',
                          "History", 11),
    "review_missing": ('IF key = "review" THEN p.active', 'IF key = "review" THEN <<>>', "Review", 2),
    "review_last_request": ("IF review THEN p.active", "IF review THEN Ref(p.turn+1)", "Review", 9),
    "review_first": ("IF review THEN p.active", "IF review THEN Ref(1)", "Review", 18),
    **omit(r"current == e \notin", "peer revoke renew root account policy", "Local", 3),
    **{f"carry_{field}": ("!.turn = 2]", f"!.turn = 2, !.{field} = {value}]", "NoCarry", 10)
       for field, value in dict(authorized="TRUE", handles="p.handles", result="p.result",
                                inspected="p.inspected", restored="p.restored").items()},
    **omit(r"eligible == e \notin", "missing expired unfinished outstanding", "Required", 4),
    "digest_alone": ("task = p.active[1]", "TRUE", "Required", 4),
    "task_alone": ("digest = p.active[2]", "TRUE", "Required", 4),
    "skip_first": ("a = patch[1][1]", "TRUE", "Required", 5),
    "skip_second": ("b = patch[2][1]", "TRUE", "Required", 5),
    "bad_patch": ("rebuilt = patch", "TRUE", "Required", 5),
    **omit(r"e \notin", "seal alias budget", "Required", 5),
    **omit(r"e \notin", "lateGrant lateInput", "Fresh", 6),
    "discard_patch": ("IF ok THEN view", "IF ok THEN Disk", "Rebuilt", 6),
    "use_first_again": ("IF ok THEN view", "IF ok THEN First", "Rebuilt", 15),
    **{f"restore_{field}": ("!.restored = IF", f"!.{field} = {value}, !.restored = IF", "Unopened", 5)
       for field, value in dict(inspected="{1,2}", handles="{<<1,2>>}", result='"unverified"').items()},
    "unopened_script": (r'run == action \in {"run","failedRun"} /\ 1 \in p.inspected',
                        r'run == action \in {"run","failedRun"}', "Guest", 8),
    "unopened_helper": ("IF 2 \\in p.inspected THEN p.restored[2] ELSE 0", "p.restored[2]", "Guest", 8),
    "disk_script": ("input == <<p.restored[1]", "input == <<p.disk[1]", "Guest", 8),
    "previous_helper": ("THEN p.restored[2] ELSE 0", "THEN 21 ELSE 0", "Guest", 17),
    "verified_run": ('run -> "unverified"', 'run -> "verified"', "Guest", 8),
    "old_handle": ('IF action = "oldSpan" THEN 1', 'IF action = "oldSpan" THEN 2', "Exact", 8),
    "no_inspect": (r"handle \in p.handles", "TRUE", "Exact", 8),
    "disk_preimage": ("before = p.restored[2]", "before = 20", "Exact", 8),
    **{f"discard_on_{op}": ("!.active = p.active]", f'!.active = IF action = "{op}" THEN <<>> ELSE p.active]',
                           "Retained", 8) for op in ("answer", "failedRun", "error")},
    "discard_after_failed_edit": ("THEN next.id ELSE p.active", "THEN next.id ELSE <<>>", "Retained", 9),
    **omit(r"complete == e \notin", "noFinish lastEditFailed lost sync cancel", "Private", 9),
    "verified_edit": ('IF complete THEN "unverified"', 'IF complete THEN "verified"', "Private", 9),
    "lost_first_file": ("updated == <<p.restored[1]", "updated == <<10", "History", 9),
    "incremental_only": ("Delta(p.disk,updated)", "Delta(p.restored,updated)", "History", 9),
    "overwrite_receipt": ("Append(p.history,next)", "<<next>>", "History", 9),
    "roll_back": ("Start(p.history,p.active)", "Start(<<Original>>,p.active)", "History", 10),
    "never_advance": ("IF complete THEN next.id ELSE p.active", "p.active", "Progress", 9),
}
WITNESSES = {
    "Review": (r'p.key = "review" /\ p.reviewed = Ref(1)', 2),
    "Regrant": (r'p.problem = "renew" /\ Terminal /\ p.active = <<>>', 3),
    "Missing": (r'p.problem = "missing" /\ ~p.sent /\ p.active = Ref(1)', 4),
    "StaleUnopened": (r'p.problem = "staleA" /\ Terminal /\ ~p.sent', 5),
    "Drift": (r'p.problem = "lateInput" /\ Terminal /\ ~p.sent', 6),
    "RestoreOnly": (r'p.sent /\ p.restored = First /\ p.inspected = {} /\ p.handles = {}', 6),
    "OnlyHelper": (r'p.action = "run" /\ p.inspected = {2} /\ p.guest = Empty', 8),
    "OnlyScript": (r'p.action = "run" /\ p.inspected = {1} /\ p.guest = <<11,0>>', 8),
    "NoInheritedSpan": (r'p.action = "oldSpan" /\ p.inspected = {2} /\ p.pc = "return"', 8),
    "BothChanged": (r'p.history = <<Original,Child>> /\ p.inspected = {2} /\ p.active = Ref(2)', 9),
    "LostCommit": (r'p.problem = "sync" /\ p.active = Ref(1) /\ p.reviewed = Ref(1)', 10),
    "BackToDisk": (r'p.key = "base" /\ p.active = <<>> /\ p.history = <<Original,Child>>', 11),
    "ToTrusted": (r'p.turn = 2 /\ p.key = "y" /\ ~p.install /\ p.active = <<>>', 11),
    "RepeatS": (r'p.turn = 2 /\ p.key = "s" /\ p.active = <<>>', 11),
    "ChangedAgain": (r'p.turn = 2 /\ p.problem = "staleB" /\ ~p.sent', 14),
    "NewGuest": (r'p.action = "run" /\ p.guest = Second /\ p.result = "unverified"', 17),
    "ReadKeeps": (r'p.result = "answered" /\ p.active = Ref(2) /\ p.reviewed = Ref(2)', 18),
    "FailureKeeps": (r'p.action = "failedRun" /\ p.guest = Second /\ p.reviewed = Ref(2)', 18),
}


def inputs():
    source, config = (p.read_text(encoding="utf-8") for p in (MODEL, CONFIG))
    body, marker, end = source.rsplit("\n", 2)
    if set(marker) != {"="} or end:
        raise ValueError("Unexpected module terminator")
    cases = {}
    for label, (site, change, rule, steps) in MUTANTS.items():
        if source.count(site) != 1 or site == change or rule not in config.split():
            raise ValueError(f"Invalid mutation {label} at {site!r}")
        cases[label] = ("mutations", source.replace(site, change), rule, steps)
    for label, (expr, steps) in WITNESSES.items():
        rule = "Unreachable" + label
        cases[label] = ("witnesses", f"{body}\n{rule} == ~({expr})\n{marker}\n", rule, steps)
    if len({text for _, text, _, _ in cases.values()}) != len(MUTANTS) + len(WITNESSES):
        raise ValueError("Duplicate control")
    return source, config, cases


def hashes():
    return {p.name: sha256(p.read_bytes()).hexdigest()
            for p in (MODEL, CONFIG, Path(__file__), HERE / "check_sandboxed_chat.py",
                      HERE / "check.py", HERE / "audit.py", HERE / "package-lock.json")}


def audit(data):
    _, _, cases = inputs()
    row = dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2], mutations={}, witnesses={})
    for name, (group, _, rule, steps) in cases.items():
        row[group][name] = dict(violated=rule, steps=steps)
    expected = dict(files=hashes(), engines={key: dict(row, version=v) for key, v in VERSIONS.items()})
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Incomplete or inconsistent draft evidence")
    return dict(generated=GRAPH[0], states=GRAPH[1], depth=GRAPH[2],
                mutations=len(MUTANTS), witnesses=len(WITNESSES), engines=list(VERSIONS))


def check(jar, replay):
    source, config, cases = inputs()
    report = dict(files=hashes(), engines={})
    for name, command, version in list(engines(jar)):
        if name == "tlc":
            command.insert(1, "-XX:TieredStopAtLevel=1")
        row = report["engines"][name] = dict(version=version, mutations={}, witnesses={})
        if not replay:
            gen, states, depth = run(command, MODEL.stem, source, config)
            row.update(generated=gen, states=states, depth=depth)
        for label, (group, text, rule, steps) in cases.items():
            if replay and replay != label:
                continue
            try:
                result = run(command, MODEL.stem, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
            except RuntimeError as exc:
                raise RuntimeError(f"{name} failed on {label}: {exc}") from exc
            if result != dict(violated=rule, steps=steps):
                raise ValueError(f"Unexpected trace for {name} {label}: {result}")
            row[group][label] = result
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", nargs="?", type=Path, const=REPORT)
    mode.add_argument("--tlc-jar", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--replay", metavar="NAME")
    args = parser.parse_args()
    if args.audit and (args.out or args.replay is not None):
        parser.error("Audit only reads existing reports")
    if args.replay is not None and (args.replay not in MUTANTS.keys() | WITNESSES.keys() or args.out):
        parser.error("Replay one named control without --out")
    data = read(args.audit) if args.audit else check(args.tlc_jar, args.replay)
    if args.replay:
        group = "mutations" if args.replay in MUTANTS else "witnesses"
        print(json.dumps({key: data["engines"][key][group][args.replay] for key in VERSIONS}))
        return
    summary = audit(data)
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

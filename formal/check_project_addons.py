#!/usr/bin/env python3
"""Check the project add-on protocol separately from historical release suites."""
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

MODEL = HERE / "ProjectAddons.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
GRAPH = (7029, 1934, 7)  # generated, distinct, complete BFS depth

# Keep source edits unique. Changing an unrelated guard or violating the
# wrong property is a failed check, even if an engine found a counterexample.
MUTANTS = {
    **{f"ignore_{right}": (f'("{right}" \\notin needed \\/ "{right}" \\in allowed)', "TRUE", "InputRights", 2)
       for right in ("skills", "extensions", "code")},
    **{f"drop_{right}": (r'needed \subseteq allowed', f'(needed \\ {{"{right}"}}) \\subseteq allowed',
                         "ReceiptRights", 2) for right in ("skills", "extensions", "code")},
    "demand_unused": ('!.load = InputsFit(needed, allowed)', '!.load = needed = allowed', "InputRights", 2),
    "demand_extra": ('!.accept = PlanFits(needed, allowed)', '!.accept = needed = allowed', "ReceiptRights", 2),
    **{f"accept_{choice}": ("ok == Eligible(choice)", f'ok == choice = "{choice}" \\/ Eligible(choice)', "Explicit", 2)
       for choice in ("stale", "implicit", "unpinned", "skillsDenied", "extensionsDenied",
                      "codeDenied", "mcp", "bare", "noHistory")},
    "share_history": ("!.history = ~changed", "!.history = TRUE", "Selection", 2),
    "reset_on_grant": ("!.prefix = a.prefix", "!.prefix = FALSE", "Selection", 3),
    "hook_grant": ("fresh == key", 'fresh == key = "hook" \\/ key', "Human", 3),
    "cancel_grant": ("fresh == key", 'fresh == key = "cancel" \\/ key', "Human", 3),
    **{f"reuse_{choice}": ('reuse == key = "reuse" /\\ a.plan = "bundle"',
                           f'reuse == key = "reuse" /\\ a.plan \\in {{"bundle","{choice}"}}',
                           "ExactBinding", 3) for choice in ("reverse", "revised", "empty", "inline")},
    "old_ticket": ("!.ticket = IF fresh THEN 2", "!.ticket = IF fresh THEN 1", "Renewed", 3),
    **{f"send_after_{fault}": ("send == Current", f'send == Current \\/ a.fault = "{fault}"',
                                "FreshRequest", 5)
       for fault in ("renew","revoke","account","project","policy","receipt","limit","skill","pack")},
    **{f"use_after_{fault}": ("ok == Current", f'ok == (Current \\/ a.fault = "{fault}")',
                               "FreshOperation", 6)
       for fault in ("renew","revoke","policy","skill","pack")},
    **{f"install_after_{fault}": ("publish == Current", f'publish == (Current \\/ a.fault = "{fault}")',
                                   "Install", 7)
       for fault in ("renew","revoke","receipt","skill","pack")},
    "live_selection": ("active == IF send THEN a.receipt", "active == IF send THEN a.plan", "Paused", 4),
    "wrong_project": ("active == IF send THEN a.receipt", 'active == IF send THEN "bundle"', "PlanBound", 4),
    "eager_all": ('body == IF active = "inline"', 'body == IF active # "empty"', "Inline", 4),
    "name_prefix": ('slots /\\ ref = "exact"', 'slots /\\ ref # "none"', "Mention", 4),
    "fabricate_slots": ("slots == active \\in Bundles", 'slots == active # "empty"', "Catalog", 4),
    **{f"accept_{op}": ('slot == a.slots /\\ op \\in {"slot1","slot2"}',
                          f'slot == a.slots /\\ op \\in {{"slot1","slot2","{op}"}}', "SlotScope", 5)
       for op in ("alias","absent")},
    "swap_slots": ('(op = "slot1") =', '(op = "slot2") =', "Order", 5),
    **{f"addon_{op}": ('op \\in {"extension","code"}',
                         f'op \\in {{"extension","code","{op}"}}', "LocalOnly", 5)
       for op in ("outside","write","delegate")},
    "project_write": ('edit == op = "edit" /\\ a.grant = "trusted"',
                      'edit == op = "edit"', "Authority", 5),
    "project_command": ('host == op = "host" /\\ a.grant = "full"',
                        'host == op = "host"', "Authority", 5),
    **{f"auto_{op}": ("(slot \\/ local \\/ edit \\/ host)",
                       f'(slot \\/ local \\/ edit \\/ host \\/ op = "{op}")', "Advisory", 5)
       for op in ("adviceEdit","adviceHost","claim")},
    "skip_grade": ('!.verified = Current /\\ check = "pass"', '!.verified = Current /\\ check # "fail"', "Independent", 6),
    "publish_failure": ('publish == Current /\\ check # "fail"', "publish == Current", "Install", 6),
}

PROBES = {
    "NoTools": (r'a.pc = "policy" /\ a.needed = {} /\ a.allowed = {} /\ a.load /\ a.accept', 2),
    "ExtraRight": (r'a.needed = {"extensions"} /\ a.allowed = {"extensions","code"} /\ a.accept', 2),
    "WrongRight": (r'a.needed = {"skills"} /\ a.allowed = {"code"} /\ ~a.load /\ ~a.accept', 2),
    "AllTools": (r'a.pc = "policy" /\ a.needed = LocalRights /\ a.load /\ a.accept', 2),
    "ExactReselection": (r'a.choice = "restored" /\ a.key = "reuse" /\ a.used /\ ~a.history', 5),
    "Clear": (r'a.choice = "empty" /\ ~a.history /\ a.pc = "grant"', 2),
    "DenyChanged": (r'a.choice = "stale" /\ a.pc = "denied" /\ a.history', 2),
    "NoReorderReuse": (r'a.choice = "reverse" /\ a.key = "reuse" /\ a.pc = "denied"', 3),
    "FreshSamePlan": (r'a.plan = "bundle" /\ a.key = "trusted" /\ a.ticket = 2 /\ a.prefix', 3),
    "PausedFull": (r'a.grant = "full" /\ a.ref = "exact" /\ a.sent /\ a.active = "empty"', 4),
    "StoredFull": (r'a.grant = "full" /\ a.plan = "bundle" /\ a.op = "host" /\ a.used', 5),
    "NoLiveSlot": (r'a.grant = "full" /\ a.op = "slot1" /\ ~a.used', 5),
    "Inline": (r'a.grant = "read" /\ a.body = "all" /\ ~a.slots', 4),
    "Exact": (r'a.ref = "exact" /\ a.body = "alpha" /\ a.slots', 4),
    "Near": (r'a.ref = "near" /\ a.body = "none" /\ a.slots', 4),
    "NormalSlot": (r'a.op = "slot1" /\ a.found = "alpha" /\ a.plan = "bundle"', 5),
    "ReverseSlot": (r'a.op = "slot1" /\ a.found = "beta" /\ a.plan = "reverse"', 5),
    "RevisedSecond": (r'a.op = "slot2" /\ a.found = "beta" /\ a.plan = "revised"', 5),
    **{f"Read_{op}": (f'a.grant = "read" /\\ a.used /\\ a.op = "{op}"', 5)
       for op in ("code","extension")},
    "Reused": (r'a.key = "reuse" /\ a.used /\ a.op = "extension"', 5),
    "PendingReplacement": (r'a.faultAt = "reply" /\ a.fault = "renew" /\ a.pc = "denied"', 6),
    "LiveStale": (r'a.faultAt = "ready" /\ a.grant = "full" /\ a.fault = "skill" /\ a.pc = "denied"', 5),
    "PublicationHeld": (r'a.faultAt = "review" /\ a.fault = "pack" /\ a.check = "pass" /\ ~a.verified /\ ~a.published', 7),
    "Unchecked": (r'a.check = "unchecked" /\ a.published /\ ~a.verified', 6),
    "Verified": (r'a.check = "pass" /\ a.published /\ a.verified', 6),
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
        raise ValueError("Incomplete or inconsistent add-on evidence")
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

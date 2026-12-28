#!/usr/bin/env python3
"""Exhaust the common directory model offline, replay one case, or audit the recorded evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "selected")]
import check
from check_sandboxed_chat import VERSIONS, read
from verify import bounded_engines, change

BASE = "96d1f9557f1e3842328e5889eedb2d09e10d8a77"
CODE = {
    "src/agent/sandbox.rs": "76c1f6d9934f4cf1a3a235b9c6c3f8b1a5c2211d7ed0c5e701bb2d0be279c09a",
    "src/sandbox.rs": "33ae9249395469b9bb1f89c593ec1bf99de05d3fd0bfe62cc6957b1c49e7ff93",
    "src/sandbox/layout.rs": "360b2f90af7a778d3048ffd8a53a3571512b1e749ae8012f52ce09a5563bef3f",
    "src/sandbox/runner.rs": "b52f3cc62a7a54a9fc7a47af30d3f0362efa6c9bf31a9db7a607ebc6735ba2c0",
    "src/store/trust.rs": "fdc029729132f5ea45f50f986a1cd9a88129f50c7ed493addcda4d90f3985307",
    "scripts/check_sandbox.py": "cb5fb9c5e465cbe2d1b0779c66d7360ed4575153bbca154f49460398da3f142d",
    "scripts/check_sandbox_streams.py": "572e9524b9f012522e720e1eaf58910af0c4b27d4736309eaa0c32f70dd4ded1",
    "scripts/check_sandbox_nested.py": "dc9ec0e3828917a5378b956edc039602acd49a0035511f0038abf3316f34be3a",
}
MODEL = HERE / "CommonLayout.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
# The common edit is two states. Each case contributes five states and a loop.
SCENARIOS = 176
GRAPH = (2 + 6 * SCENARIOS, 2 + 5 * SCENARIOS, 7)
MUTATIONS = {
    "rename_patch": ("<<i,Copy[i],work[i]>>", "<<i,Host[i],work[i]>>", "Private", 2),
    "renew_draft": ("IF grant = s.ticket", "IF grant > 0", "Private", 3),
    "renew_during_turn": ("IF now = s.ticket", "IF TRUE", "Private", 5),
    "write_through": ("!.disk = s.disk", "!.disk = s.work", "Private", 7),
    "save_scratch": ("!.draft = s.draft]", "!.draft = IF s.run THEN s.tree ELSE s.draft]", "Private", 7),
    "retain_open": ("!.opened = {}", "!.opened = s.opened", "Fresh", 3),
    "read_after_loss": ("IF s.grant > 0 THEN s.selected", "IF TRUE THEN s.selected", "Fresh", 4),
    "ticket_letter_only": (r"s.grant > 0 /\ s.grant = s.ticket", "s.grant > 0", "Reject", 6),
    "prefer_alias": (r"~clash /\ (~keep", "(~keep", "Reject", 6),
    "ignore_ceiling": ("cut >= 2", "cut >= 1", "Reject", 6),
    "mix_volumes": ("cut >= 2", "(cut = 0 \\/ cut >= 2)", "Reject", 6),
    "cwd_sets_root": ("IF keep THEN Depth(s.opened) ELSE 0",
                      'IF s.cmd = "above1" THEN 3 ELSE IF keep THEN Depth(s.opened) ELSE 0', "Reject", 6),
    "empty_tail": ('(a[1] # "up" \\/ a[3] # <<>>)', "TRUE", "Reject", 6),
    "normalize_cwd": (r"cwd == prefix \o a[3]",
                      r'cwd == IF s.cmd = "internal" THEN anchor ELSE prefix \o a[3]', "Reject", 6),
    "normalize_entry": ("cwd \\o a[4]", r'IF s.cmd = "argument" THEN anchor \o <<"main.mjs">> ELSE cwd \o a[4]',
                        "Reject", 6),
    "allow_missing": (r"fits /\ present", "fits", "Reject", 6),
    "allow_file_at_root": ("Len(path) >= 2", "Len(path) >= 1", "Reject", 6),
    "allow_hidden": ('{"..",".hidden"}', '{".."}', "Reject", 6),
    "allow_reserved": ('Head(path) # "bolt_sandbox_driver"', "TRUE", "Reject", 6),
    "allow_case_pair": ('Head(a) = "APPS"', "FALSE", "Reject", 6),
    "allow_duplicate": ("Len(a) <= Len(b)", "Len(a) < Len(b)", "Reject", 6),
    "allow_file_prefix": ("Len(a) <= Len(b)", "Len(a) = Len(b)", "Reject", 6),
    "ignore_count": ("Cardinality(s.opened) <= 4", "TRUE", "Reject", 6),
    "ignore_bytes": (r"15 \notin s.opened", "TRUE", "Reject", 6),
    "refuse_deep": ("cut >= 2", "cut >= 4", "Useful", 7),
    "drop_helper": (r"s.work[i]>> : i \in s.opened", r"s.work[i]>> : i \in s.opened \ {2}", "Whole", 6),
    "partial_on_error": ("IF launch THEN rows ELSE {}", "rows", "Whole", 6),
    "unrequested_file": ("THEN rows ELSE", r'THEN rows \cup {<<17,<<"extra","x.py">>,170>>} ELSE',
                         "Whole", 6),
    "unneeded_parent": ("IF keep THEN Depth(s.opened) ELSE 0",
                        "IF keep THEN IF Depth(s.opened) = 4 THEN 3 ELSE Depth(s.opened) ELSE 0", "Minimal", 6),
    "wrong_cwd": ("!.cwd = cwd", "!.cwd = anchor", "Binding", 6),
    "mix_layouts": ("<<i,paths[i],s.work[i]>>", "<<i,IF i = 2 THEN Copy[i] ELSE paths[i],s.work[i]>>",
                    "OneLayout", 6),
    "stale_disk": ("<<i,paths[i],s.work[i]>>", "<<i,paths[i],Disk[i]>>", "Contents", 6),
    "stale_draft": ("IF draft = {} THEN s.disk ELSE s.work", "s.work", "Contents", 6),
    "miss_forward": ('Dependency(2,<<"lib"', 'Dependency(1,<<"lib"', "Imports", 7),
    "miss_reverse": ('Dependency(2,<<"apps"', 'Dependency(1,<<"apps"', "Imports", 7),
    "host_fallback": ("IF hits = {} THEN 0", 'IF hits = {} THEN IF s.run /\\ s.cmd = "main" THEN 20 ELSE 0',
                      "Imports", 7),
}
WITNESSES = {
    "Closest": r's.run /\ s.cmd = "main" /\ s.selected = {1,3} /\ s.cwd = <<"store">> /\ s.observed = 0',
    "Both": (r's.run /\ s.cmd = "main" /\ s.observed = 22 /\ s.cwd = <<"apps","store">> /\ '
             r's.tree = {<<1,<<"apps","store","main.mjs">>,11>>,<<2,<<"lib","Core Kit","fee.mjs">>,22>>}'),
    "Reverse": r's.run /\ s.cmd = "fee" /\ s.observed = 11 /\ s.cwd = <<"lib","Core Kit">>',
    "Nested": r's.run /\ s.cmd = "far" /\ s.selected = {1,6} /\ s.observed = 11 /\ s.cwd = <<"archive">>',
    "Deeper": r's.run /\ s.cmd = "fee" /\ s.observed = 11 /\ s.cwd = <<"work","lib","Core Kit">>',
    "Sibling": r's.run /\ s.cmd = "side" /\ s.selected = 1..4 /\ s.cwd = <<"apps","other">>',
    "Subfolder": r's.run /\ s.cmd = "view" /\ s.selected = 1..4 /\ s.cwd = <<"apps","store","src">>',
    "Regrant": r's.event = "regrant" /\ s.run /\ s.cmd = "main" /\ s.observed = 20 /\ s.draft = {}',
    "Replaced": r's.event = "late" /\ s.selected = {1,2,6} /\ s.legal /\ ~s.run /\ s.grant # s.ticket',
    "NoGrant": r's.event = "off" /\ s.opened = {} /\ ~s.run /\ s.tree = {}',
    "NoRaise": r's.cmd = "above1" /\ ~s.run /\ s.cut = 4',
    "NoVolume": r's.cmd = "main" /\ s.selected = {1,2,7} /\ ~s.run /\ s.cut = 1',
    "NoMix": r's.cmd = "main" /\ s.selected = {1,2,8} /\ ~s.run /\ s.cut = 0',
    "Flat": r's.cmd = "copy" /\ s.run /\ <<8,<<"folder4","other.py">>,80>> \in s.tree',
    "Unique": r's.cmd = "alias" /\ s.selected = {1,2} /\ s.run /\ s.cwd = <<>> /\ s.entry = <<"project","main.mjs">>',
    "Alias": r's.cmd = "alias" /\ s.selected = {1,5} /\ ~s.run /\ s.tree = {}',
    "Explicit": r's.cmd = "explicit" /\ s.selected = {1,5} /\ s.run /\ s.entry = <<"store","project","main.mjs">>',
    "Absent": r's.cmd = "fee" /\ s.selected = {1} /\ ~s.run /\ s.tree = {}',
}


def variants():
    model = MODEL.read_text(encoding="utf-8")
    cfg = CONFIG.read_text(encoding="utf-8")
    rules = cfg.split("INVARIANTS")[1].split("PROPERTY")[0].split()
    if set(rules) != {row[2] for row in MUTATIONS.values()} or len(set(rules)) != len(rules):
        raise ValueError("Each invariant must occur once and have a negative control")
    if set(MUTATIONS) & set(WITNESSES) or "graph" in MUTATIONS or "graph" in WITNESSES:
        raise ValueError("Duplicate replay name")
    seen = {model}
    yield "graph", model, cfg, None, GRAPH
    for name, (old, new, rule, steps) in MUTATIONS.items():
        mutant = change(model, old, new)
        if mutant in seen:
            raise ValueError("Duplicate control " + name)
        seen.add(mutant)
        yield name, mutant, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, steps
    for name, probe in WITNESSES.items():
        rule = "Never" + name
        witness = model[:model.rindex("\n===")] + f"\n{rule} == ~(End /\\ {probe})\n====\n"
        yield name, witness, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, GRAPH[-1]


def bindings():
    # A matching source export can be checked without Git. A newer checkout
    # must still have the exact historical implementation available locally.
    local = (MODEL, CONFIG, HERE / "verify_layout.py", HERE.parent / "check.py", HERE.parent / "recorded.py",
             HERE.parent / "selected/verify.py", HERE.parent / "check_sandboxed_chat.py",
             HERE.parent / "audit.py", HERE.parent / "package-lock.json")
    inputs = {p.relative_to(ROOT).as_posix(): check.sha(p) for p in local}
    if len(BASE) != 40 or not CODE:
        raise ValueError("Missing implementation binding")
    for name, digest in CODE.items():
        path = ROOT / name
        if not path.is_file() or path.is_symlink() or check.sha(path) != digest:
            raw = subprocess.check_output(["git", "--no-lazy-fetch", "show", f"{BASE}:{name}"],
                                          cwd=ROOT, timeout=10)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Inconsistent historical input " + name)
        inputs[name] = digest
    return inputs


def suite(jar=None, replay=None):
    engines = bounded_engines(jar) if jar else ((k, None, v) for k, v in VERSIONS.items())
    data = dict(revision=BASE, inputs=bindings(), scenarios=SCENARIOS, engines={})
    for name, command, version in engines:
        row = data["engines"][name] = dict(version=version, mutations={}, witnesses={})
        for label, source, config, rule, steps in variants():
            if replay and replay != label:
                continue
            expected = dict(violated=rule, steps=steps) if rule else steps
            try:
                found = check.run(command, MODEL.stem, source, config, rule) if command else expected
            except RuntimeError as exc:
                raise RuntimeError(f"{name} failed {label}") from exc
            if found != expected:
                raise ValueError(f"{name} {label} returned {found}, expected {expected}")
            if rule:
                row["mutations" if label in MUTATIONS else "witnesses"][label] = found
            else:
                row.update(generated=found[0], distinct=found[1], depth=found[2])
        if command:
            summary = found if replay else f"{GRAPH}, {len(MUTATIONS)} mutations, {len(WITNESSES)} witnesses"
            print(name, version, summary, flush=True)
    return data


def encode(data):
    return (json.dumps(data, allow_nan=False, sort_keys=True, indent=2) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", nargs="?", const=REPORT, type=Path)
    mode.add_argument("--tlc-jar", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--record", type=Path)
    output.add_argument("--replay", choices=[case[0] for case in variants()])
    args = parser.parse_args()
    if args.audit and (args.record or args.replay):
        parser.error("Audit only reads an existing report")
    try:
        data = read(args.audit) if args.audit else suite(args.tlc_jar, args.replay)
        raw = encode(data)
        if raw != encode(suite(replay=args.replay)):
            raise ValueError("Incomplete or inconsistent common layout evidence")
        if args.record:
            with args.record.open("xb") as stream:
                stream.write(raw)
        elif args.audit:
            print("Matched revision, hashes, pinned engines, graph, mutations and witnesses")
        elif not args.replay and REPORT.read_bytes() != raw:
            raise ValueError("Changed common layout evidence")
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

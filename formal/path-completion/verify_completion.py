#!/usr/bin/env python3
"""Check Sandboxed Tab handoff in two offline engines or audit the paired evidence."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "selected")]
import check
from check_sandboxed_chat import VERSIONS, omit, read
from verify import bounded_engines, change

MODEL = HERE / "PathCompletion.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
SOURCES = (
    "src/chat/completion.rs", "src/chat.rs", "src/sandbox.rs", "src/store/trust.rs", "src/source/across.rs",
    "crates/bolt-core/src/editor.rs", "crates/bolt-core/src/editor/completion.rs",
    "crates/bolt-core/src/editor/composer.rs", "crates/bolt-core/src/editor/frame.rs",
    "crates/bolt-core/src/terminal.rs", "scripts/check_sandbox_tab.py",
)
OLD = "4c62d9b54cf3b7903e4e8db5f49cc34afbdcfdc6"
SLOT = "6392dce5bc2fb76f7bd25913ca9ee518e39b55be"
WAKE = "e1cbe2537500dfe213198af19dff3ff8d1f48a35"
FIXED = "fdd430854cc9397a35b4974e31bd4bf2dff0cc4a"
PINS = {
    OLD: "9c0013eb1a01456cf62e2a3c00123c5a2c9ac3303274e8088f5ff58e2306b6bc",
    SLOT: "93111ba46776a38a38830431b8fb35b62a3750dc01ccd6c52dc5d846b4d156c9",
    WAKE: "1ce445e92493422bc600bc65fe358873c2861463f72a028c4c8ab4cb32a700a7",
    FIXED: "9ea046017748bb401f3cdff98e168a4e6f7b8d85e122be5de3ff94677120c69f",
}
CASES = 83
GRAPH = (1061, 880, 12)

MUTANTS = {
    **omit(r"ok == Mode \notin", "paste middle small syntax scope permission noGrant", "Explicit", 2),
    "release_on_cancel": ("!.implicit = Key", "!.owner = FALSE, !.implicit = Key", "Ownership", 4),
    "hold_through_send": ("!.phase = 2, !.owner = FALSE", "!.phase = 2, !.owner = TRUE", "Ownership", 4),
    "skip_ticket": (r's.menu = "waiting" /\ s.grant = 1', r's.menu = "waiting" /\ s.grant > 0', "BeforeRead", 3),
    "read_after_cancel": (r'allowed == s.menu = "waiting" /\ s.grant', "allowed == s.grant", "BeforeRead", 7),
    "ignore_revocation": (r"current == s.read /\ grant = 1", "current == s.read", "Checked", 6),
    "accept_invalid": ('valid == s.packet = "names"', r'valid == s.packet \in {"names","invalid"}', "Checked", 6),
    "accept_disconnect": ('valid == s.packet = "names"', r'valid == s.packet \in {"names","lost"}', "Checked", 6),
    "prefer_reply": ("take == shown", r'take == shown \/ At = "queued"', "Checked", 6),
    "wait_for_exit": (r'shown == At \in', r'shown == s.phase = 4 /\ At \in', "Checked", 6),
    "reuse_receiver": ('attached == s.menu = "waiting"', r'attached == s.menu \in {"waiting","secondWait"}', "NoLate", 9),
    "drop_on_shrink": ("DropSmall == FALSE", "DropSmall == TRUE", "NoSubmit", 5),
    "send_partial": (r'!.implicit = Key = "Enter" /\ s.menu = "none"', '!.implicit = Key = "Enter"', "NoSubmit", 4),
    "contact_model": ("!.calls = 0", "!.calls = 1", "NoSubmit", 6),
    "open_on_tab": ("!.started = ok", "!.started = ok, !.body = ok", "NoSubmit", 2),
    "resolve_in_batch": ("Immediate == FALSE", "Immediate == TRUE", "InputSafe", 7),
    "overwrite_input": ('!.phase = 3, !.packet', '!.phase = 3, !.draft = IF @ = "edited" THEN "filled" ELSE @, !.packet', "InputSafe", 7),
    "miss_escape": ("!.escaped = TRUE", "!.escaped = FALSE", "Cancelled", 5),
    "two_reads": (r'ELSE s.owner \/ s.menu = "waiting"', 'ELSE s.menu = "waiting"', "Exclusive", 5),
    "join_thread": ("Join == FALSE", "Join == TRUE", "Handoff", 7),
    "lose_second": ('!.menu = "nextChoice"', '!.menu = "note"', "Response", 11),
    "trust_filled_text": (r"use == enter /\ now = 1", "use == enter", "SubmitGate", 10),
    "trust_new_ticket": ("now = 1", "now > 0", "SubmitGate", 10),
    "skip_file_gate": ('Mode # "file"', "TRUE", "SubmitGate", 10),
}

# Each pair flips a specified historical branch. Probe an actual outcome,
# independent of which other failure the mutated full graph would find first.
PAIRS = {
    "Handoff": ("Join", r'At = "shown" /\ Mode = "retry" /\ s.phase = 3 /\ s.pc = "submit"',
                "s.busy", r's.next /\ ~s.busy', 8),
    "Batch": ("Immediate", r'At = "batch" /\ Key = "Enter" /\ s.pc = "retry" /\ ~s.visible',
              's.draft = "filled"', r's.draft = "original" /\ ~s.implicit', 7),
    **{"Tiny" + stage: ("DropSmall", rf'At = "small{stage}" /\ Key = "Enter" /\ s.pc = "retry"',
                        r's.implicit /\ s.draft = "sent"', r'~s.implicit /\ s.draft = "original"', depth)
       for stage, depth in (("Wait", 5), ("Shown", 7))},
}
WITNESSES = {
    "QueuedEnter": (r'At = "queued" /\ Key = "Enter" /\ s.pc = "retry" /\ ~s.implicit /\ s.draft = "original"', 7),
    "EscReply": (r'At = "reading" /\ s.escaped /\ s.pc = "retry" /\ s.phase = 3 /\ s.packet = "none"', 8),
    "Reading": (r'Mode = "stalled" /\ End /\ s.owner /\ s.busy', 7),
    "Stopped": (r'Mode = "later" /\ s.tried = 2 /\ s.next /\ s.pc = "submit"', 7),
    "OldSender": (r'At = "gap" /\ s.phase = 3 /\ s.menu = "secondWait" /\ s.packet = "none"', 9),
    "NextReady": (r'At = "shown" /\ s.handed = 3 /\ s.phase = 3 /\ s.menu = "nextChoice"', 10),
    "Disconnect": (r'Mode = "disconnect" /\ End /\ ~s.read /\ ~s.implicit /\ ~s.painted', 10),
    "Renewed": (r'Mode = "renew" /\ End /\ ~s.read /\ ~s.painted', 10),
    "MidRead": (r'Mode = "during" /\ End /\ s.read /\ ~s.painted', 10),
    "Late": (r'Mode = "after" /\ End /\ s.painted /\ s.submit /\ ~s.body', 10),
    "NewTicket": (r'Mode = "replace" /\ End /\ s.grant = 2 /\ s.submit /\ ~s.body', 10),
    "Viewed": (r'Mode = "view" /\ End /\ s.painted /\ s.submit /\ s.body', 10),
}


def variants():
    text, cfg = MODEL.read_text(), CONFIG.read_text()
    rules = cfg.split("INVARIANTS")[1].split("PROPERTY")[0].split()
    if set(rules) != {m[2] for m in MUTANTS.values()} or len(rules) != len(set(rules)):
        raise ValueError("Each invariant must have a negative control")
    yield "graph", "graph", text, cfg, None, GRAPH
    for label, (old, new, rule, depth) in MUTANTS.items():
        yield "mutants", label, change(text, old, new), f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, depth
    for group in ("before", "fixed", "witnesses"):
        for name in WITNESSES if group == "witnesses" else PAIRS:
            source = text
            if group == "witnesses":
                label, (probe, depth) = name, WITNESSES[name]
            else:
                branch, common, old, new, depth = PAIRS[name]
                if group == "before":
                    source = change(text, branch + " == FALSE", branch + " == TRUE")
                label = group + name
                probe = common + r" /\ " + (old if group == "before" else new)
            rule = "Never" + label
            model = source[:source.rindex("\n===")] + f"\n{rule} == ~({probe})\n====\n"
            yield group, label, model, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, depth


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def implementations(saved=None):
    # Full runs use Git objects only. Audit can verify a report in a clean
    # source archive without Git, Java or a JavaScript runtime.
    if saved is None:
        saved = {rev: {n: sha256(subprocess.check_output(
            ["git", "--no-lazy-fetch", "show", f"{rev}:{n}"], cwd=ROOT, timeout=10)).hexdigest()
                       for n in SOURCES} for rev in PINS}
    if set(saved) != set(PINS) or any(set(saved[r]) != set(SOURCES)
                                     or sha256(encode(saved[r])).hexdigest() != PINS[r] for r in PINS):
        raise ValueError("Implementation or fixture pins differ")
    return saved


def suite(inputs, jar=None, replay=None):
    local = (MODEL, CONFIG, HERE / "verify_completion.py", HERE.parent / "check.py", HERE.parent / "recorded.py",
             HERE.parent / "selected/verify.py", HERE.parent / "check_sandboxed_chat.py",
             HERE.parent / "audit.py", HERE.parent / "package-lock.json", *[ROOT / "experiments/terminal/path-menu" / n
                 for n in ("handoff.py", "handoff-before.json", "handoff-after.json", "resize.py",
                           "resize-before.json", "resize-after.json", "time_menu.py", "queued-boundary.json")])
    data = dict(implementations=inputs, cases=CASES, engines={},
                inputs={p.relative_to(ROOT).as_posix(): check.sha(p) for p in local})
    engines = bounded_engines(jar) if jar else ((k, None, v) for k, v in VERSIONS.items())
    for name, command, version in engines:
        row = data["engines"][name] = dict(version=version, mutants={}, before={}, fixed={}, witnesses={})
        for group, label, model, cfg, rule, depth in variants():
            if replay and replay != label:
                continue
            expected = dict(violated=rule, steps=depth) if rule else depth
            try:
                found = check.run(command, MODEL.stem, model, cfg, rule) if command else expected
            except RuntimeError as exc:
                raise RuntimeError(f"{name} failed {label}") from exc
            if found != expected:
                raise ValueError(f"{name} {label} returned {found}, expected {expected}")
            if rule:
                row[group][label] = found
            else:
                row.update(generated=found[0], distinct=found[1], depth=found[2])
        if command:
            summary = found if replay else f"{GRAPH}, {len(MUTANTS)} mutations, {len(PAIRS)} pairs, {len(WITNESSES)} witnesses"
            print(name, version, summary, flush=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", nargs="?", const=REPORT, type=Path)
    mode.add_argument("--tlc-jar", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--record", type=Path)
    output.add_argument("--replay", choices=[case[1] for case in variants()])
    args = parser.parse_args()
    if args.audit and (args.record or args.replay):
        parser.error("Audit only reads an existing report")
    try:
        if args.audit:
            data = read(args.audit)
            if not isinstance(data, dict) or not isinstance(data.get("implementations"), dict):
                raise ValueError("Missing implementation records")
            inputs = implementations(data["implementations"])
        else:
            inputs = implementations()
            data = suite(inputs, args.tlc_jar, args.replay)
        if encode(data) != encode(suite(inputs, replay=args.replay)):
            raise ValueError("Incomplete or inconsistent path completion evidence")
        raw = json.dumps(data, sort_keys=True, indent=2).encode() + b"\n"
        if args.record:
            with args.record.open("xb") as stream:
                stream.write(raw)
        elif args.audit:
            print("Matched four revisions, hashes, engines, graph, mutations and witnesses")
        elif not args.replay and REPORT.read_bytes() != raw:
            raise ValueError("Changed path completion evidence")
    except (ValueError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

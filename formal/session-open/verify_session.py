#!/usr/bin/env python3
"""Check session navigation with two offline engines, or audit their recorded results."""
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
from check_sandboxed_chat import VERSIONS, read
from verify import bounded_engines, change

MODEL = HERE / "SessionOpen.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
SOURCES = (
    "src/chat.rs", "src/chat/checkpoint.rs", "src/chat/start.rs", "src/chat/memory.rs",
    "src/chat/statusline.rs", "src/store/session.rs", "src/policy.rs", "src/ui.rs", "src/sink.rs",
    "crates/bolt-core/src/editor.rs", "scripts/check_sessions_tty.py", "scripts/check_session_switch.py",
)
BEFORE = "89dabec56e2afc208e7ce127b24aa048559075c5"
FIXED = "0a558b0ec97c2dc3ee3579a8d46ecc146824120a"
PINS = {BEFORE: "bef0ac660139785ebbd79dded8e8372014aeaf9ada425526acd2af661506cdd1",
        FIXED: "c7d0a67cc8fd3c14129b20e891de04a21e1cb67ea791d6ef5912912b43151a2e"}
CASES = 110
GRAPH = (9 * CASES, 8 * CASES, 8)
SELECTION = ("files", "test", "pins", "glob", "witness", "follow")


def guard(omit=None):
    return "clear == Event \\notin {" + ",".join(f'"{k}"' for k in SELECTION if k != omit) + "}"


MUTANTS = {
    "show_foreign": ("Owner(i) = 1", "TRUE", "Page", 3),
    "show_old_policy": ("Rule(i) = 1", "TRUE", "Page", 3),
    "show_unresolved": ("i # 6", "TRUE", "Page", 3),
    "lost_list": ("IF ok THEN s.buffer ELSE s.page", "s.buffer", "Page", 3),
    "reuse_prior_page": ("!.page = <<>>,", "!.page = s.page,", "Page", 3),
    "skip_list_root": ('Event # "listProject"', "TRUE", "Page", 3),
    "skip_list_policy": ('Event # "listPolicy"', "TRUE", "Page", 3),
    "sort_again": ("page[row]", "s.order[row]", "Reference", 4),
    "allow_prefix": ('page[row]\n                   [] Arg = "A"', 'page[row]\n                   [] Arg \\in {"A","prefix"}', "Reference", 4),
    "accept_zero_pad": ('row == CASE Arg = "1"', 'row == CASE Arg \\in {"1","01"}', "Reference", 4),
    "keep_row_on_forget": ('page == IF Event \\in {"forget","project"}', 'page == IF Event = "project"', "Reference", 4),
    "keep_row_in_new_project": ('page == IF Event \\in {"forget","project"}', 'page == IF Event = "forget"', "Reference", 4),
    **{"ignore_" + k: (guard(), guard(k), "Scope", 5) for k in SELECTION},
    "skip_retain": ('Event # "retain"', "TRUE", "Scope", 5),
    "skip_root": ("Owner(id) = s.root", "TRUE", "Scope", 5),
    "skip_policy": ("Rule(id) = s.policy", "TRUE", "Scope", 5),
    "skip_unsettled": ('Event # "unsettled"', "TRUE", "Valid", 6),
    "wrong_receipt": ('Event # "receipt"', "TRUE", "Valid", 6),
    "miss_replacement": ("Owner(id) = root", "TRUE", "Valid", 6),
    "miss_revocation": ("Rule(id) = policy", "TRUE", "Valid", 6),
    "miss_interrupt": ('Event # "stop"', "TRUE", "Valid", 6),
    "false_ack": (r's.ready /\ Event # "flush"', "s.ready", "NoFalseSuccess", 8),
    "attach_preview": (r's.ready /\ Op # "view"', "s.ready", "Unchanged", 8),
    "switch_before_ack": (r"(Historical \/ s.ack)", "TRUE", "Unchanged", 8),
    "use_old_latest": ('IF Event = "append" THEN 12 ELSE 11', "11", "Attached", 8),
    "keep_page": ("IF apply THEN <<>> ELSE @", "@", "Attached", 8),
    "restore_choice": ("permission |-> 0", "permission |-> s.chat.permission", "NoRights", 8),
    "restore_ticket": ("grant |-> 0", "grant |-> s.chat.grant", "NoRights", 8),
    "cache_namespace": ("cache |-> 0", "cache |-> s.chat.cache", "Cold", 8),
    "cache_preference": ("pref |-> FALSE", "pref |-> TRUE", "Cold", 8),
    "recall_draft": ("memory |-> {}", 'memory |-> {"draft","editor"}', "Cold", 8),
    "request_model": ('!.ops = {"list"}', '!.ops = {"list","call"}', "Quiet", 2),
    "replay_effect": ('THEN {"prior"}', 'THEN {"prior","execute"}', "Quiet", 6),
    "write_on_open": ('create == load /\\ Op = "new"', "create == load", "Creation", 8),
}
# Paired probes retain the original control flow for the two identified
# differences. The rest of the historical implementation is out of scope.
PAIRS = {
    "RootReplacement": r'Op = "open" /\ Event = "lateRoot" /\ s.root = 2',
    "LatePolicy": r'Op = "open" /\ Event = "latePolicy" /\ s.policy = 2',
    "FailedConfirmation": r'Op = "open" /\ Event = "flush" /\ ~s.ack',
    "Detached": r'Op = "close" /\ Event = "flush" /\ ~s.ack',
    "EmptyFile": r'Op = "new" /\ Event = "flush" /\ s.created /\ ~s.ack',
}
WITNESSES = {
    "Pinned": r'Op = "open" /\ Arg = "1" /\ s.order = <<2,1>> /\ s.chat.id = 1',
    "Updated": r'Op = "open" /\ Arg = "1" /\ Event = "relist" /\ s.chat.id = 2',
    "Latest": r'Op = "open" /\ Arg = "1" /\ Event = "append" /\ s.chat.last = 12',
    "NoNumber": r'Op = "open" /\ Event = "short" /\ s.page = <<1>> /\ ~s.ack',
    "UseID": r'Op = "open" /\ Event = "listFlush" /\ s.shown = <<>> /\ s.chat.id = 1',
    "LookOnly": r'Op = "view" /\ Event = "files" /\ s.ack /\ s.chat.id = 3',
    "Narrow": r'Op = "open" /\ Event = "files" /\ ~s.ack /\ s.chat.cache = 8',
    "ReceiptGone": r'Op = "open" /\ Event = "receipt" /\ ~s.ack /\ s.chat.grant = 42',
    "Fresh": r'Op = "new" /\ s.created /\ s.chat.id = 9 /\ s.chat.cache = 0 /\ s.chat.memory = {}',
    "Closed": r'Op = "close" /\ s.ack /\ s.chat.id = 0 /\ s.chat.grant = 0',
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
        source = change(text, "Historical == FALSE", "Historical == TRUE") if group == "before" else text
        cases = WITNESSES if group == "witnesses" else PAIRS
        for label, probe in cases.items():
            if group != "witnesses":
                probe += r" /\ s.switched" if group == "before" else r" /\ ~s.switched /\ s.chat.id = 3"
                label = group + label
            rule = "Never" + label
            model = source[:source.rindex("\n===")] + f"\n{rule} == ~(End /\\ {probe})\n====\n"
            yield group, label, model, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule, GRAPH[-1]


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
    local = (MODEL, CONFIG, HERE / "verify_session.py", HERE.parent / "check.py", HERE.parent / "recorded.py",
             HERE.parent / "selected/verify.py", HERE.parent / "check_sandboxed_chat.py",
             HERE.parent / "audit.py", HERE.parent / "package-lock.json")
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
            raise ValueError("Incomplete or inconsistent session evidence")
        raw = json.dumps(data, sort_keys=True, indent=2).encode() + b"\n"
        if args.record:
            with args.record.open("xb") as stream:
                stream.write(raw)
        elif args.audit:
            print("Matched both revisions, hashes, engines, graph, mutations and witnesses")
        elif not args.replay and REPORT.read_bytes() != raw:
            raise ValueError("Changed session evidence")
    except (ValueError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

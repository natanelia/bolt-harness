#!/usr/bin/env python3
"""Check the bounded history viewer in isolation with Bolt's locked model runners."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "formal"))
from check import engines, require, run

MODEL = "SessionPage"
EXPECTED = (1047, 557, 5)
MUTANTS = {
    "read_without_admission": ('IF allowed THEN "first" ELSE "done"', '"first"', "Held"),
    "charge_hidden_row": (r'full == keep /\ s.limit = 1', 'full == s.limit = 1', "Window"),
    "over_read": (r'full == keep /\ s.limit = 1', 'full == FALSE', "Window"),
    "reopen_per_row": ("bound == s.held", "bound == live", "Selection"),
    "ignore_old_policy": ('row # "oldPolicy"', "TRUE", "Selection"),
    "corrupt_checkpoint": ('row # "corrupt"', "TRUE", "Selection"),
    "suppress_empty": (r'row = "empty" \/ Confirmed(row)', "Confirmed(row)", "Selection"),
    "wrong_order": ("Append(s.draft, 2)", r"<<2>> \o s.draft", "Selection"),
    "outside_window": ("Append(s.draft, 2)", "Append(s.draft, 3)", "Selection"),
    "forget_skip": (r"s.skipped \/ ~keep", "~keep", "Disclosure"),
    "ignore_final_identity": (r"root = s.held /\ gate", "gate", "Guarded"),
    "expose_denied_row": ("IF show THEN s.draft ELSE <<>>", "s.draft", "Sealed"),
    "expose_denied_hint": (r"show /\ s.skipped", "s.skipped", "Sealed"),
    "claim_current": ("!.current = FALSE", "!.current = show", "Historical"),
    "resume_session": ("!.restored = FALSE", "!.restored = show", "Inert"),
    "restore_grant": ("!.grants = 0", "!.grants = 1", "Inert"),
    "replay_effect": ("!.effects = 0", "!.effects = 1", "Inert"),
}
for failure in ("missing", "badAnchor", "denied", "pending", "unresolved"):
    MUTANTS["trust_" + failure] = (
        r'row = "empty" \/ Confirmed(row)',
        r'row \in {"empty","' + failure + r'"} \/ Confirmed(row)', "Selection")
for gate in ("policyChange", "revoked", "cancelled"):
    MUTANTS["release_" + gate] = ('gate = "ok"', r'gate \in {"ok","' + gate + '"}', "Guarded")
WITNESSES = {
    "SwapRestored": r's.during = "B" /\ s.last = "A" /\ s.second = "foreign" /\ s.page = <<1>> /\ s.incomplete',
    "HeldPair": r's.during = "B" /\ s.last = "A" /\ s.page = <<1,2>> /\ ~s.incomplete',
    "HiddenBeforeEmpty": r's.limit = 1 /\ s.second = "empty" /\ s.page = <<2>> /\ s.incomplete',
    "HiddenWindow": r'Published /\ s.page = <<>> /\ s.incomplete /\ s.second = "missing"',
    "FullEarly": r's.page = <<1>> /\ s.second = "none" /\ ~s.incomplete',
    "Replaced": r's.last = "B" /\ s.control = "ok" /\ s.draft = <<1,2>> /\ ~Published',
    "Revoked": r's.last = "A" /\ s.control = "revoked" /\ s.draft = <<1,2>> /\ ~Published',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Use the pinned TLC jar in place of tla-ts.")
    engine, cmd, version = list(engines(parser.parse_args().tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    text = (HERE / (MODEL + ".tla")).read_text(encoding="utf-8")
    cfg = (HERE / (MODEL + ".cfg")).read_text(encoding="utf-8")
    coverage = run(cmd, MODEL, text, cfg)
    require(coverage == EXPECTED, f"Coverage drift in {MODEL}. Got {coverage}.")
    failures, reached = {}, {}
    for name, (before, after, rule) in MUTANTS.items():
        require(text.count(before) == 1, f"Ambiguous mutation {name}")
        failures[name] = run(cmd, MODEL, text.replace(before, after), cfg, rule)
    for name, expression in WITNESSES.items():
        rule = "Unreachable" + name
        changed = text.rstrip().rstrip("=").rstrip() + f"\n{rule} == ~({expression})\n====\n"
        reached[name] = run(cmd, MODEL, changed, cfg + f"\nINVARIANT {rule}\n", rule)
    print(json.dumps(dict(engine=engine, version=version, generated=coverage[0], distinct=coverage[1],
                          depth=coverage[2], model=hashlib.sha256(text.encode()).hexdigest(),
                          config=hashlib.sha256(cfg.encode()).hexdigest(), mutations=failures,
                          witnesses=reached), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

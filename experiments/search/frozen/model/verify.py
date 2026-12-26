#!/usr/bin/env python3
"""Bounded research checks. Run from the Bolt source root with the locked formal tools."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

# Use the existing checker runner without registering lab cases in the release suite.
sys.path.insert(0, str(Path("formal").resolve(strict=True)))
from check import engines, require, run

HERE = Path(__file__).resolve().parent
MODEL = "FrozenSelection"
EXPECTED = (459, 241, 7)
DAMAGED = {
    "implicit": ('ok == input = "ok"', r'ok == input \in {"ok","implicit"}', "TwoWalks"),
    "unscreened": ('ok == input = "ok"', r'ok == input \in {"ok","unsafe"}', "TwoWalks"),
    "incomplete": ('ok == input = "ok"', r'ok == input \in {"ok","incomplete"}', "TwoWalks"),
    "short_capture": ("!.walks = r.walks + 1", "!.walks = r.walks", "TwoWalks"),
    "unseen_caller": ('ready == delta = "match"', r'ready == delta \in {"match","membership"}', "TwoWalks"),
    "changed_omissions": ('ready == delta = "match"', r'ready == delta \in {"match","omissions"}', "TwoWalks"),
    "initial_revocation": (r'show == gate \in {"ok","lateWrite"}',
                           r'show == gate \in {"ok","lateWrite","revoked"}', "InitialRight"),
    "wrong_scope": (r'gate = "ok" /\ r.held', r'gate \in {"ok","scope"} /\ r.held', "NewRequest"),
    "changed_policy": (r'gate = "ok" /\ r.held', r'gate \in {"ok","policy"} /\ r.held', "NewRequest"),
    "wrong_revision": (r'gate = "ok" /\ r.held', r'gate \in {"ok","differentRevision"} /\ r.held', "NewRequest"),
    "use_as_pin": (r'kind == mode \in {"history","currency"}',
                   r'kind == mode \in {"history","currency","narrow"}', "NoGrant"),
    "bad_bytes": ('show == gate = "ok"', r'show == gate \in {"ok","badSeal"}', "CurrentRight"),
    "ignored_cancel": ('show == gate = "ok"', r'show == gate \in {"ok","cancel"}', "CurrentRight"),
    "late_revocation": ('show == gate = "ok"', r'show == gate \in {"ok","revoked"}', "CurrentRight"),
    "stale_caller": (r'ready == ~verify \/ delta = "match"',
                     r'ready == ~verify \/ delta \in {"match","membership"}', "Currency"),
    "no_fresh_walk": ('verify == r.mode = "currency"', "verify == FALSE", "Currency"),
    "write_before_display": (r'old /\ gate = "lateWrite"', 'gate = "lateWrite"', "Currency"),
    "mislabeled": ('IF old THEN "historical"', 'IF old THEN "rechecked"', "Historical"),
    "reopened_after_restart": ('!.held = FALSE, !.pc = "done"', '!.held = gate = "restart", !.pc = "done"', "Disposed"),
}
WITNESSES = {
    "HistoricalChange": r'r.label = "historical" /\ r.change = "membership"',
    "FreshCheck": r'r.label = "rechecked" /\ r.walks = 3',
    "NewCallerBlocks": r'r.pc = "done" /\ r.mode = "currency" /\ r.change = "membership" /\ r.label = "none"',
    "Cancelled": r'r.finalGate = "cancel" /\ r.label = "none" /\ ~r.held',
    "Restarted": r'r.begin = "restart" /\ ~r.used /\ ~r.held',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Run pinned TLC in place of tla-ts.")
    jar = parser.parse_args().tlc_jar
    engine, cmd, version = list(engines(jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    text = (HERE / (MODEL + ".tla")).read_text(encoding="utf-8")
    cfg = (HERE / (MODEL + ".cfg")).read_text(encoding="utf-8")
    coverage = run(cmd, MODEL, text, cfg)
    require(coverage == EXPECTED, f"Unexpected state counts {coverage}")
    mutants, reached = {}, {}
    for label, (site, replacement, rule) in DAMAGED.items():
        require(text.count(site) == 1, f"Ambiguous mutation {label}")
        mutants[label] = run(cmd, MODEL, text.replace(site, replacement), cfg, rule)
    for label, state in WITNESSES.items():
        probe = "Unreachable" + label
        changed = text.rstrip().rstrip("=").rstrip() + f"\n{probe} == ~({state})\n====\n"
        reached[label] = run(cmd, MODEL, changed, cfg + f"\nINVARIANT {probe}\n", probe)
    print(json.dumps(dict(engine=engine, version=version, generated=coverage[0], distinct=coverage[1],
                          depth=coverage[2], model=hashlib.sha256(text.encode()).hexdigest(),
                          config=hashlib.sha256(cfg.encode()).hexdigest(), mutations=mutants,
                          witnesses=reached), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

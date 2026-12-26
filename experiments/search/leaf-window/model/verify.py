#!/usr/bin/env python3
"""Check a speculative leaf window. Run from a trusted Bolt checkout with formal dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path("formal").resolve(strict=True)))
from check import engines, require, run

HERE = Path(__file__).resolve().parent
MODEL = "LeafWindow"
EXPECTED = (1569, 1241, 8)

# An explicit control shape keeps "a counterexample exists" separate from
# "this is the intended budget/order counterexample".
ORIGINAL_GATE = (r"Dispatch == OriginalGate /\ r.prior + Payload + Reserve <= Cap",
                 "Dispatch == OriginalGate")
EARLY_ERROR = ('wait == r.prefix = "waiting"',
               r'wait == r.prefix = "waiting" /\ ~(r.worker \in {"suffixLimit","suffixBlocked"})')
EARLY = (ORIGINAL_GATE, EARLY_ERROR)
DELAYED = (ORIGINAL_GATE,)
MUTATIONS = {
    "early_error": (EARLY, "Ordered"),
    "stolen_charge": (DELAYED, "Ordered"),
    "short_unknown_bound": ((("ELSE 2 * File", "ELSE 2"),), "Covered"),
    "unbilled_failure": (((r'amount == IF n <= Payload THEN n ELSE 0',
                           r'amount == IF n <= Payload /\ r.s # "invalid" THEN n ELSE 0'),), "Charged"),
    "overread": ((("amount == IF n <= Payload", "amount == IF n <= File"),), "WithinCap"),
    "discard_error": ((('ELSE IF retry THEN tail ELSE r.worker',
                        'ELSE IF retry THEN tail ELSE "ok"'),), "Ordered"),
    "duplicate_read": ((('retry == ~failed /\\ r.worker = "defer"',
                         r'retry == ~failed /\ r.worker \in {"defer","ok"}'),), "Complete"),
}
WAITING = r'r.known /\ r.prior = 8 /\ r.x = 1 /\ r.y = 1 /\ r.bad /\ r.s = "oversize"'
TIGHT = r'r.known /\ r.prior = 8 /\ r.x = 1 /\ r.y = 3 /\ r.bad /\ r.s = "data"'
WITNESSES = {
    "EagerSkipsPrefix": (EARLY, WAITING + r' /\ r.paused /\ r.answer = "suffixLimit" /\ Serial = "prefixBlocked"'),
    "DelayedStealsByte": (DELAYED, TIGHT + r' /\ r.paused /\ r.charged = 1 /\ r.answer = "prefixLimit" /\ Serial = "prefixBlocked"'),
    "GuardedPreservesOrder": ((), WAITING + r' /\ r.paused /\ r.worker = "suffixLimit" /\ r.answer = "prefixBlocked"'),
    "GuardedFallsBack": ((), TIGHT + r' /\ ~r.fired /\ r.spent = Cap /\ r.answer = "prefixBlocked"'),
    "ChargedScreeningFailure": ((), r'~r.known /\ r.fired /\ r.charged = 1 /\ r.spent = Cap /\ r.answer = "suffixBlocked"'),
    "ParallelSpill": ((), r'r.fired /\ r.s = "spill" /\ r.worker = "defer" /\ r.answer = "ok"'),
}


def edited(source, changes):
    for before, after in changes:
        require(source.count(before) == 1, f"Mutation site absent or ambiguous. {before}")
        source = source.replace(before, after)
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Use pinned TLC instead of tla-ts.")
    args = parser.parse_args()
    engine, cmd, version = list(engines(args.tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    source = (HERE / (MODEL + ".tla")).read_text(encoding="utf-8")
    cfg = (HERE / (MODEL + ".cfg")).read_text(encoding="utf-8")
    coverage = run(cmd, MODEL, source, cfg)
    require(coverage == EXPECTED, f"Unexpected state counts {coverage}")
    mutants, reached = {}, {}
    for label, (changes, rule) in MUTATIONS.items():
        # Isolate the predicted invariant. A different failure cannot satisfy this control.
        reduced = f"SPECIFICATION Spec\nINVARIANT {rule}\n"
        mutants[label] = run(cmd, MODEL, edited(source, changes), reduced, rule)
    for label, (changes, state) in WITNESSES.items():
        probe = "Unreachable" + label
        text = edited(source, changes).rstrip().rstrip("=").rstrip()
        text += f'\n{probe} == ~(r.pc = "done" /\\ {state})\n====\n'
        reached[label] = run(cmd, MODEL, text, f"SPECIFICATION Spec\nINVARIANT {probe}\n", probe)
    print(json.dumps(dict(engine=engine, version=version, generated=coverage[0], distinct=coverage[1],
                          depth=coverage[2], model=hashlib.sha256(source.encode()).hexdigest(),
                          config=hashlib.sha256(cfg.encode()).hexdigest(), mutations=mutants,
                          witnesses=reached), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

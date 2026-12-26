#!/usr/bin/env python3
"""Check the finite Code Mode group. Run from the trusted Bolt source root."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path("formal").resolve(strict=True)))
from check import engines, require, run, sha

MODEL = Path(__file__).resolve().with_name("SearchGroup.tla")
CONFIG = MODEL.with_suffix(".cfg")
MUTATIONS = {
    "allow_mixed_fields": ('g.shape # "mixed"', "TRUE", "Atomic"),
    "accept_undecoded": ('g.shape # "wrong"', "TRUE", "Atomic"),
    "singleton": ("{2,3,4}", "{1,2,3,4}", "Atomic"),
    "five_terms": ("{2,3,4}", "{2,3,4,5}", "Atomic"),
    "check_first_only": ('Q[i] # "invalid"', 'Q[1] # "invalid"', "Atomic"),
    "ignore_duplicate": ("i = j \\/ Q[i] # Q[j]", "TRUE", "Atomic"),
    "reject_exact_fit": ("g.left >= N", "g.left > N", "Atomic"),
    "free_wrapper": ("g.left - g.wrap", "g.left", "Budget"),
    "one_charge": ("g.left - N", "g.left - 1", "Budget"),
    "skip_authority": ('IF allow THEN "read"', 'IF TRUE THEN "read"', "Authorized"),
    "wrong_order": ("key == Q[i]", "key == Q[1]", "Results"),
    "include_unselected": ("OTHER       -> 0", "OTHER       -> 1", "Results"),
    "shared_cap": ("n == Count(key)", "n == IF i = 1 THEN Count(key) ELSE 0", "Results"),
    "lose_absence": ("!.evidence = Append", "!.evidence = IF n = 0 THEN g.evidence ELSE Append", "Evidence"),
    "wrong_revision": ('<<key,n,"sealed">>', '<<key,n,"old">>', "Evidence"),
    "early_disclosure": ('!.pc = IF i = N', '!.sent = g.rows, !.pc = IF i = N', "Guarded"),
    "publish_stale": ('IF g.check = "same"', 'IF g.check \\in {"same","source"}', "Guarded"),
    "publish_changed_pack": ('IF g.check = "same"', 'IF g.check \\in {"same","pack"}', "Guarded"),
    "publish_revoked": ('IF g.check = "same"', 'IF g.check \\in {"same","revoked"}', "Guarded"),
    "drop_valid_reply": ("THEN g.rows ELSE <<>>", "THEN <<>> ELSE <<>>", "Complete"),
}

# Each expression describes an observable state. Negating it as an invariant
# requires an actual trace into that state, not just success on other paths.
PROBES = {
    "ExactPair": r'g.shape = "pair" /\ g.start = 2 /\ g.wrap = 0 /\ g.left = 0 /\ Len(g.sent) = 2',
    "Dense": r'g.shape = "three" /\ g.sent = << <<"aba",25,24,TRUE>>,<<"missing",0,0,FALSE>>,<<"ba",50,24,TRUE>> >> /\ Len(g.evidence) = 3',
    "NestedFour": r'g.shape = "four" /\ g.start = 5 /\ g.wrap = 1 /\ g.left = 0 /\ Len(g.sent) = 4',
    "OneShort": r'g.shape = "four" /\ g.start = 4 /\ g.wrap = 1 /\ g.left = 3 /\ ~g.paid',
    "BadTail": r'g.shape = "bad" /\ g.start = 8 /\ g.wrap = 0 /\ g.left = 8 /\ ~g.paid',
    "Denied": r'g.paid /\ ~g.granted /\ g.rows = <<>>',
    "Interrupted": r'g.check = "pending" /\ Len(g.evidence) = 2 /\ Len(g.rows) < N /\ g.sent = <<>>',
    "Stale": r'g.check = "source" /\ Len(g.rows) = 4 /\ g.sent = <<>>',
    "PackChanged": r'g.check = "pack" /\ g.wrap = 1 /\ Len(g.rows) = 2 /\ g.sent = <<>>',
    "Revoked": r'g.check = "revoked" /\ Len(g.rows) = 3 /\ g.sent = <<>>',
}


def coverage():
    """Independent path count for the baseline, including terminal stuttering."""
    # Each tuple is (group width, passes full validation). Seven invalid shapes
    # still enter the wrapper, but never enter the before-dispatch guard.
    forms = [(2, True), (3, True), (4, True), (0, False), (1, False), (5, False),
             (2, False), (2, False), (3, False), (2, False)]
    states = terminals = depth = 0
    for width, valid in forms:
        for initial in range(9):
            for wrapper in (0, 1):
                # Entry, a conditional plan, one rejection or denial, and its loop.
                states += 2 + (initial >= wrapper)
                terminals += 1
                if valid and initial >= wrapper + width:
                    # One precheck and one full result. Each read can be
                    # interrupted. Four guard samples lead to four deliveries.
                    states += 2 + 2 * width + 2 * 4
                    terminals += width + 4
                    depth = max(depth, 6 + width)
    return states + terminals, states, depth


def variants(source, config):
    body, marker, end = source.rsplit("\n", 2)
    require(set(marker) == {"="} and not end, "Unexpected module terminator")
    for label, (old, new, rule) in MUTATIONS.items():
        require(source.count(old) == 1 and old != new, "Bad mutation site " + label)
        require(rule in config.split(), "Missing invariant " + rule)
        yield "mutations", label, source.replace(old, new), rule
    for label, expr in PROBES.items():
        rule = "Unreachable" + label
        goal = rf'{rule} == ~(g.pc = "done" /\ {expr})'
        yield "witnesses", label, f"{body}\n{goal}\n{marker}\n", rule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Use pinned TLC instead of tla-ts.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--static", action="store_true", help="Check mutation sites and counts only.")
    mode.add_argument("--model-only", action="store_true", help="Skip mutations and reachability probes.")
    args = parser.parse_args()
    source, cfg = (path.read_text(encoding="utf-8") for path in (MODEL, CONFIG))
    cases = list(variants(source, cfg))
    require(len({text for _, _, text, _ in cases}) == len(cases), "Duplicate variant")
    expected = coverage()
    require(expected == (1457, 1050, 10), "Unexpected finite path count")
    if args.static:
        print(json.dumps(dict(expected=expected, mutations=len(MUTATIONS), witnesses=len(PROBES), engines_run=0)))
        return
    engine, cmd, version = list(engines(args.tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    counts = run(cmd, MODEL.stem, source, cfg)
    require(counts == expected, f"Unexpected coverage {counts}, expected {expected}")
    result = dict(engine=engine, version=version, generated=counts[0], distinct=counts[1],
                  depth=counts[2], model=sha(MODEL), config=sha(CONFIG), mutations={}, witnesses={})
    if not args.model_only:
        for group, label, text, rule in cases:
            result[group][label] = run(cmd, MODEL.stem, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Check historical claims, explicit patch validation and a mixed-session audit."""
import argparse
import json
from pathlib import Path
import sys

MODEL = Path(__file__).resolve().with_name("ReceiptUpgrade.tla")
CONFIG = MODEL.with_suffix(".cfg")
MUTATIONS = {
    "restore_rights": ("!.copied = FALSE", "!.copied = TRUE", "HistoricalOnly"),
    "restore_context": ("!.context = FALSE", "!.context = TRUE", "HistoricalOnly"),
    "repeat_effect": ("!.effects = FALSE", "!.effects = TRUE", "HistoricalOnly"),
    "refresh_on_recover": ("!.live = FALSE", "!.live = TRUE", "HistoricalOnly"),
    "overwrite_recorded": ('!.recorded = u.old[9]', '!.recorded = "stale"', "HistoricalOnly"),
    "rewrite_old": ('!.recorded = u.old[9]', '!.recorded = u.old[9], !.old = Append(u.old,"edit")',
                    "HistoricalOnly"),
    "trust_old_checker": ("same == now = u.old[2]", "same == TRUE", "Freshness"),
    "always_stale": ("same == now = u.old[2]", "same == FALSE", "Freshness"),
    "one_old_claim": ("IF same THEN 6 ELSE 0", "IF same THEN 6 ELSE 1", "Freshness"),
    "resume_old_contract": ('THEN u.checker = 8 ELSE', 'THEN TRUE ELSE', "NoReuse"),
    "export_stale": ('ELSE u.review = "verified"', 'ELSE op = "export"', "NoReuse"),
    "regrade_stored": ('ELSE u.review = "verified"', 'ELSE op = "candidate"', "NoReuse"),
    "unselected_patch": (r'allow /\ post = "Gray"', 'post = "Gray"', "Pinned"),
    "wrong_postimage": (r'allow /\ post = "Gray"', 'allow', "Pinned"),
    "skip_base": ('IF start THEN "base"', 'IF start THEN "patch"', "FreshBase"),
    "reuse_base": ("!.before = e", "!.before = u.old[7]", "FreshBase"),
    "skip_candidate": ('THEN "patch" ELSE "done"', 'THEN "seal" ELSE "done"', "FreshPatch"),
    "reuse_candidate": ("!.after = e", "!.after = u.old[8]", "FreshPatch"),
    "duplicate_base": ("!.after = e", "!.after = u.before", "FreshPatch"),
    "overwrite_task": ('fresh == <<"check9",', 'fresh == <<"repair8",', "Issued"),
    "stale_contract": ('u.checker,"c9","Grey"', 'u.checker,"c8","Grey"', "Issued"),
    "different_diff": ('u.revision,"diff"', 'u.revision,"otherDiff"', "Issued"),
    "restore_read": ('append == selected', 'append == TRUE', "Mixed"),
    "attach_regrade": ('Append(u.turns,"answered9")', 'Append(u.turns,"check9")', "Mixed"),
    "torn_first": (r'(i = 1 /\ u.damage = "tornFirst")', 'FALSE', "CompleteAudit"),
    "pending_middle": (r'(i = 2 /\ u.damage = "pendingMiddle")', 'FALSE', "CompleteAudit"),
    "torn_last": (r'(i = 3 /\ u.damage = "tornLast")', 'FALSE', "CompleteAudit"),
    "latest_only": ("Append(u.visited,u.turns[i])", "Append(u.visited,u.turns[3])", "CompleteAudit"),
    "short_audit": ("i = Len(u.turns)", "i = 2", "CompleteAudit"),
}
for phase, rev, rule in (("base", '"Grey"', "FreshBase"), ("candidate", "u.revision", "FreshPatch")):
    site = f"IF Pass(e,{rev})"
    for error in ("missing", "failure", "otherRevision", "oldContract"):
        MUTATIONS[f"{phase}_{error}"] = (site, site + rf' \/ sample = "{error}"', rule)
for barrier in ("changed", "revoked", "unsynced"):
    MUTATIONS["publish_" + barrier] = ('ok == guard = "ready"', rf'ok == guard = "ready" \/ guard = "{barrier}"', "Issued")

# Each probe requires an actual counterexample to an unreachability assertion.
PROBES = {
    "Original": r'u.checker = 8 /\ u.recorded = "verified" /\ u.review = "verified" /\ u.claims = 6',
    "OldExport": r'u.path = "export" /\ u.recorded = "verified" /\ u.claims = 0 /\ u.result = "stale"',
    "OldCandidate": r'u.path = "candidate" /\ u.review = "stale" /\ ~u.started',
    "OldFailure": r'u.path = "from" /\ u.result = "blocked" /\ ~u.started',
    "WrongPin": r'u.permit /\ u.revision = "Red" /\ u.result = "stale" /\ u.before = <<>>',
    "NoRights": r'~u.permit /\ u.revision = "Gray" /\ u.result = "blocked" /\ ~u.started',
    "FailedBase": r'u.before = <<"c9","Grey",<<0,0,1>> >> /\ u.after = <<>>',
    "ShortPatch": r'u.after = <<"c9","Gray",<<0,1>> >> /\ u.receipt = <<>>',
    "OldPatch": r'u.after = u.old[8] /\ u.gate = "none" /\ u.receipt = <<>>',
    "Revoked": r'u.gate = "revoked" /\ u.receipt = <<>>',
    "Unconfirmed": r'u.gate = "unsynced" /\ u.result = "withheld"',
    "FreshPatch": r'u.review = "stale" /\ u.result = "verified" /\ u.read = "denied" /\ u.turns = Turns',
    "Mixed": r'u.gate = "ready" /\ u.review = "stale" /\ u.audit = "answered" /\ Len(u.visited) = 3',
    "EarlierTorn": r'u.damage = "tornFirst" /\ u.audit = "unresolved" /\ Len(u.visited) = 1',
    "Unsettled": r'u.damage = "pendingMiddle" /\ u.audit = "unresolved" /\ Len(u.visited) = 2',
}


def coverage():
    """Count unique prefixes of complete paths independently of the model checker."""
    paths = [("recover", "old")]
    upgraded = ("recover", "new")
    for use in ("resume", "export", "candidate", "noRightsWrong", "noRightsExact", "wrong"):
        paths.append((*upgraded, use))
    valid = (*upgraded, "exact")
    for step, faults in (("baseline", 4), ("candidate", 4), ("issued", 3), ("append", 1)):
        paths.extend((*valid, f"{step}-{i}") for i in range(faults))
        valid = (*valid, step)
    for case, visited in (("intact", 3), ("first", 1), ("pending", 2), ("last", 3)):
        paths.append((*valid, case, *range(visited)))
    states = {path[:n] for path in paths for n in range(len(path) + 1)}
    # All branches retain their choices, so they cannot merge. Every terminal
    # contributes one extra generated state via its explicit self-loop.
    return len(states) + len(paths), len(states), max(map(len, paths)) + 1


def variants(source, config):
    body, marker, end = source.rsplit("\n", 2)
    if set(marker) != {"="} or end:
        raise ValueError("Unexpected module terminator")
    for label, (old, new, rule) in MUTATIONS.items():
        if source.count(old) != 1 or old == new or rule not in config.split():
            raise ValueError("Invalid mutation site or invariant for " + label)
        yield "mutations", label, source.replace(old, new), rule
    for label, expr in PROBES.items():
        rule = "Unreachable" + label
        goal = rf'{rule} == ~(u.pc = "done" /\ {expr})'
        yield "witnesses", label, f"{body}\n{goal}\n{marker}\n", rule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formal", type=Path, default=Path("formal"),
                        help="Trusted Bolt formal directory containing check.py and locked dependencies.")
    parser.add_argument("--tlc-jar", type=Path, help="Use pinned TLC instead of tla-ts.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--static", action="store_true", help="Only check mutation sites and path counts.")
    mode.add_argument("--model-only", action="store_true", help="Omit faults and reachability probes.")
    args = parser.parse_args()
    source, cfg = (p.read_text(encoding="utf-8") for p in (MODEL, CONFIG))
    cases = list(variants(source, cfg))
    expected = coverage()
    if expected != (63, 40, 12) or len({text for _, _, text, _ in cases}) != len(cases):
        raise ValueError("Unexpected path coverage or duplicate variant")
    if args.static:
        print(json.dumps(dict(expected=expected, mutations=len(MUTATIONS), witnesses=len(PROBES), engines_run=0)))
        return
    sys.path.insert(0, str(args.formal.resolve(strict=True)))
    from check import engines, require, run, sha

    engine, cmd, version = list(engines(args.tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    counts = run(cmd, MODEL.stem, source, cfg)
    require(counts == expected, f"Unexpected graph {counts}, expected {expected}")
    report = dict(engine=engine, version=version, generated=counts[0], distinct=counts[1],
                  depth=counts[2], model=sha(MODEL), config=sha(CONFIG), mutations={}, witnesses={})
    if not args.model_only:
        for group, label, text, rule in cases:
            report[group][label] = run(cmd, MODEL.stem, text, f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

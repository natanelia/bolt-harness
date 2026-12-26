#!/usr/bin/env python3
"""Check terminal delivery in the two pinned formal engines or audit a six-case pipe probe."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path("formal").resolve(strict=True)))
from check import engines, require, run, sha

MODEL = Path(__file__).resolve().with_name("TerminalDelivery.tla")
CONFIG = MODEL.with_suffix(".cfg")
EXPECTED = (320, 220, 5)
KEEP = r'keep == d.ack \/ Rank(d.saved) <= Rank("partial")'
MUTATIONS = {
    "lost_receipt": ('!.saved = d.task', '!.saved = "none"', "Durable"),
    "erase_on_loss": ('!.route = path', '!.route = path, !.saved = IF ack THEN d.saved ELSE "partial"', "Durable"),
    "duplicate_terminal": ("IF full THEN 1", "IF full THEN 2", "Single"),
    "prefix_is_complete": ('full == path \\in {"read","detached","late"}',
                           'full == path # "closed"', "Single"),
    "late_as_ack": ('ack == path \\in {"read","detached"}', 'ack == full', "Barrier"),
    "guess_after_loss": ('IF seen THEN d.saved ELSE "unknown"', "d.saved", "Client"),
    "flush_means_parsed": ('d.frames = 1 /\\ d.route # "detached"', 'd.ack', "Client"),
    "alpha8_overwrite": (KEEP, 'keep == d.ack', "Priority"),
    "ignore_delivery": (KEEP, 'keep == TRUE', "Priority"),
    "lost_effect": (KEEP, r'keep == d.ack \/ (Rank(d.saved) <= 6 /\ d.saved # "unresolved")', "Priority"),
    "lost_cancellation": (KEEP, r'keep == d.ack \/ (Rank(d.saved) <= 6 /\ d.saved # "cancelled")', "Priority"),
    "lost_failure": (KEEP, r'keep == d.ack \/ (Rank(d.saved) <= 6 /\ d.saved # "failed")', "Priority"),
    "compare_exit_codes": (KEEP, r'keep == d.ack \/ Code(d.saved) >= 5', "Priority"),
    "consult_subscriber": (KEEP, r'keep == d.client # "unknown" \/ Rank(d.saved) <= 6', "Priority"),
}

# Input verdict, delivery outcome, process exit, client's known verdict.
# These six cases correspond to the blocked-pipe driver. In particular
# closed-final and closed-pages differ in the durable task's outcome.
CASES = {
    "delivered":       ("answered", "read",    0,   "answered"),
    "closed-final":    ("answered", "closed",  5,   "unknown"),
    "closed-pages":    ("partial", "closed",   5,   "unknown"),
    "paused-pages":    ("partial", "stalled",  5,   "unknown"),
    "interrupt-input": ("cancelled", "read",   130, "cancelled"),
    "interrupt-pages": ("cancelled", "stalled",130, "unknown"),
}
ADDITIONAL = {
    "unresolved-effect": ("unresolved", "stalled", 6, "unknown"),
    "required-failure":  ("failed", "closed",      1, "unknown"),
    "checked-patch":     ("verified", "read",      0, "verified"),
    "late-terminal":     ("answered", "late",      5, "answered"),
    "detached-client":   ("verified", "detached",  0, "unknown"),
}


def witnesses():
    for label, (status, route, code, client) in (CASES | ADDITIONAL).items():
        name = label.title().replace("-", "")
        yield name, (rf'Done /\ d.saved = "{status}" /\ d.route = "{route}" '
                     rf'/\ d.code = {code} /\ d.client = "{client}"')
    yield "ExitFirst", r'd.exited /\ d.client = "pending"'
    yield "ObservedFirst", r'~d.exited /\ d.client = "answered"'


def observations(path):
    """Check event observations and process exits separately from recorded task status."""
    with path.open("rb") as stream:
        header = json.loads(next(stream))
        require(header["schema"] == "bolt.client-output/1", "Wrong pipe study")
        rows = list(map(json.loads, stream))
    require(len(rows) == len(CASES) and {r["case"] for r in rows} == CASES.keys(), "Incomplete pipe study")
    wrong = {}
    for row in rows:
        label = row["case"]
        status, _, code, client = CASES[label]
        require(row["recorded"] == status and row["intact"] is True
                and row["client_terminal"] is (client != "unknown")
                and type(row["expected_exit"]) is int and row["expected_exit"] == code,
                f"Changed case or receipt in {label}")
        if type(row["actual_exit"]) is not int or row["actual_exit"] != code:
            wrong[label] = dict(expected=code, actual=row["actual_exit"])
    print(json.dumps(dict(binary=header["binary"], cases=len(rows), wrong=wrong, sha256=sha(path)),
                     sort_keys=True, indent=2))
    return int(bool(wrong))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tlc-jar", type=Path)
    mode.add_argument("--observations", type=Path, help="Check the six CLI observations without running a model")
    mode.add_argument("--static", action="store_true", help="Check mutation sites and names only")
    mode.add_argument("--model-only", action="store_true", help="Run just the baseline with tla-ts")
    args = parser.parse_args()
    if args.observations is not None:
        return observations(args.observations)
    text = MODEL.read_text(encoding="utf-8")
    cfg = CONFIG.read_text(encoding="utf-8")
    body, marker, end = text.rsplit("\n", 2)
    require(set(marker) == {"="} and not end, "Unexpected TLA+ module terminator")
    for label, (site, replacement, rule) in MUTATIONS.items():
        require(text.count(site) == 1 and site != replacement and rule in cfg.split(), f"Bad mutation {label}")
    probes = dict(witnesses())
    require(len(probes) == len(CASES) + len(ADDITIONAL) + 2, "Duplicate witness name")
    if args.static:
        print(json.dumps(dict(mutations=len(MUTATIONS), witnesses=len(probes))))
        return 0
    engine, cmd, version = list(engines(args.tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    name = MODEL.stem
    coverage = run(cmd, name, text, cfg)
    require(coverage == EXPECTED, f"Unexpected coverage {coverage}")
    mutations, reached = {}, {}
    if not args.model_only:
        for label, (site, replacement, rule) in MUTATIONS.items():
            mutations[label] = run(cmd, name, text.replace(site, replacement), cfg, rule)
        for label, condition in probes.items():
            probe = "Unreachable" + label
            modified = f"{body}\n{probe} == ~({condition})\n{marker}\n"
            reached[label] = run(cmd, name, modified, cfg + f"\nINVARIANT {probe}\n", probe)
    print(json.dumps(dict(engine=engine, version=version, model=sha(MODEL), config=sha(CONFIG),
                          generated=coverage[0], distinct=coverage[1], depth=coverage[2],
                          mutations=mutations, witnesses=reached), sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

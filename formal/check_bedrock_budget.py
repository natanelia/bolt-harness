#!/usr/bin/env python3
"""Check the Bedrock budget protocol separately from historical release suites."""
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

MODEL = HERE / "BedrockBudget.tla"
CONFIG = MODEL.with_suffix(".cfg")
REPORT = MODEL.with_suffix(".report.json")
VERSIONS = {"tla-ts": "0.0.24", "tlc": "1.8.0"}
GRAPH = (1829, 987, 8)  # generated, distinct, complete BFS depth

# Change a single guard or expression. A counterexample for a different
# invariant, or at a different shortest distance, fails the run.
MUTANTS = {
    "ignore_read_rate": ("Highest(ReadRate(c),WriteRate(c))", "WriteRate(c)", "ExactPeak", 2),
    "ignore_write_rate": ("Highest(ReadRate(c),WriteRate(c))", "ReadRate(c)", "Ceiling", 2),
    "ignore_base_rate": ("Highest(4, Highest", "Highest(0, Highest", "ExactPeak", 2),
    "floor": ("x + 3*o + 3", "x + 3*o", "RoundOnce", 2),
    "omit_allowance": ("Round(x,o) == 1 +", "Round(x,o) == 0 +", "RoundOnce", 2),
    "round_classes": ("Round((i-r-w)*4 + r*ReadRate(c) + w*WriteRate(c), o)",
                      "Round((i-r-w)*4 + r*ReadRate(c), o) + Round(w*WriteRate(c),0) - 1",
                      "RoundOnce", 2),
    "double_reads": ("(i-r-w)*4", "(i-w)*4", "RoundOnce", 2),
    "double_writes": ("(i-r-w)*4", "(i-r)*4", "RoundOnce", 2),
    "miss_equal": ("prior + Peak(c) <= 15", "prior + Peak(c) < 15", "Boundary", 2),
    "overdraw": ("prior + Peak(c) <= 15", "prior + Peak(c) <= 16", "Boundary", 2),
    "skip_full_quote": ("Fits(c,prior) /\\ (~opt", "TRUE /\\ (~opt", "Within", 3),
    **{f"permit_{error}": (r"allow == e \notin GateErrors",
                          f'allow == (e \\notin GateErrors \\/ e = "{error}")', "Admitted", 2)
       for error in ("consent", "strict", "expired", "target", "schema", "unknownField",
                     "zeroRate", "differentSheet", "locked", "openLine", "noSpace")},
    "unpriced_checkpoint": (r'(~opt \/ c # "v1")', "TRUE", "Admitted", 2),
    "automatic_checkpoint": (r"checkpoint |-> allow /\ opt", "checkpoint |-> allow", "Checkpoint", 2),
    "drop_checkpoint": (r"checkpoint |-> allow /\ opt", "checkpoint |-> FALSE", "Checkpoint", 2),
    "under_reserve": ("!.held = IF saved THEN b.peak", "!.held = IF saved THEN 1", "Reserved", 3),
    "skip_intent": ('IF durable THEN "guard" ELSE "inspect"', '"guard"', "IntentFirst", 4),
    **{f"dispatch_{error}": ('send == e = "ok"', f'send == e \\in {{"ok","{error}"}}',
                              "Authorized", 5)
       for error in ("revoked", "expired", "sheet", "ledger", "cancel")},
    "repeat_send": ("!.sent = IF send THEN 1", "!.sent = IF send THEN 2", "Authorized", 5),
    **{f"count_{fault}": (r"report == k \notin Broken",
                          f'report == (k \\notin Broken \\/ k = "{fault}")', "Report", 6)
       for fault in ("null", "duplicate", "badType", "missingTotal", "lost", "denied")},
    "incorrect_total": ("a.total = i + a.output", "a.total >= a.output", "Report", 6),
    "output_above_max": ("a.output <= 2", "a.output <= 3", "Report", 6),
    "ordinary_only": ("!.input = IF report THEN i", "!.input = IF report THEN a.fresh", "Normalized", 6),
    "ordinary_limit": (r"priceable == report /\ i <= 3", r"priceable == report /\ a.fresh <= 3",
                       "Terms", 6),
    "v1_positive_read": (r"N(r) = 0 /\ N(w) = 0", "N(w) = 0", "Terms", 6),
    "v1_positive_write": (r"N(r) = 0 /\ N(w) = 0", "N(r) = 0", "Terms", 6),
    "v2_missing_read": (r"ELSE r # NA /\ w # NA", "ELSE w # NA", "Terms", 6),
    "v2_missing_write": (r"ELSE r # NA /\ w # NA", "ELSE r # NA", "Terms", 6),
    "cumulative_input": ("Price(b.card,i,N(a.read)", "Price(b.card,i+1,N(a.read)", "ThisRequest", 6),
    "release_uncertain": ("!.held = IF charged THEN 0 ELSE b.held", "!.held = 0", "Held", 7),
    "charge_twice": ("THEN b.spent + b.cost", "THEN b.spent + 2*b.cost", "SettledOnce", 7),
    "forget_task_gap": ("!.pending = ~recorded", "!.pending = ~charged", "Pending", 7),
    "release_invalid_action": (r'e # "ackLost" /\ b.reply # "badTool"', 'e # "ackLost"', "Release", 7),
    "release_after_loss": (r'recorded /\ e # "ackLost"', "recorded", "Release", 7),
    "retry_original": ('permit == user = "new"', 'permit == user # "inspect"', "NoRetry", 8),
    "reuse_held": (r'user = "new" /\ b.held = 0', 'user = "new"', "NoReuse", 5),
    "aggregate_v2": (r'historical == c = "v1" /\ old', 'historical == old', "Historical", 2),
    "aggregate_current": (r'old /\ bare /\ e', r'bare /\ e', "Historical", 2),
    "aggregate_positive": (r'bare /\ e # "archiveCache"', "bare", "Compatible", 2),
    "mixed_history": (r'~bare /\ e # "mixedArchive"', "~bare", "Compatible", 2),
    "wrong_effect": (r'span2 = id2 /\ exact', "exact", "Compatible", 2),
    "ignore_price": ("charge = Price(c,1,0,x,0)", "TRUE", "Compatible", 2),
    "ignore_balance": ("balance = 1 + Price(c,1,x,0,0)", "TRUE", "Compatible", 2),
    "ignore_hold": ("quote = Peak(c)", "TRUE", "Compatible", 2),
    "ignore_total": (r'(historical \/ detailed) /\ e # "wrongTotal"', r'(historical \/ detailed)',
                     "Compatible", 2),
    "mixed_classes": (r'ELSE a = read /\ d = write', 'ELSE N(a)+N(d) = read+write', "Compatible", 2),
    "cache_without_price": ('THEN N(a) + N(d) = 0', 'THEN TRUE', "Compatible", 2),
    **{f"replay_{name}": (r'lines == id1 = 1 /\ id1 # id2 /\ e \notin {"extraLine","field","overlap"}',
                           f'lines == (id1 = 1 /\\ id1 # id2 /\\ e \\notin {{"extraLine","field","overlap"}}) \\/ e = "{name}"',
                           "Compatible", 2)
       for name in ("extraLine", "field", "overlap")},
    "coverage_per_report": ("Rate(rc,attempts)", "Rate(rc,reports)", "Coverage", 2),
    "missing_read_zero": ("cached |-> IF reads THEN cached ELSE NA",
                          "cached |-> IF reads THEN cached ELSE 0", "ReadDetail", 2),
    "subtract_writes": ("new |-> IF reads THEN input - cached", "new |-> IF reads THEN input - cached - added",
                        "ReadDetail", 2),
    "missing_write_zero": ("written |-> IF writes THEN added ELSE NA",
                           "written |-> IF writes THEN added ELSE 0", "WriteDetail", 2),
    "ordinary_unreported": (r"ordinary |-> IF reads /\ writes", "ordinary |-> IF reads", "Ordinary", 2),
    "hits_per_attempt": ("Rate(positive,rc)", "Rate(positive,attempts)", "Incidence", 2),
    "uncovered_input": ("Rate(cached,Part(a)+Part(d))", "Rate(cached,input)", "Share", 2),
    "partial_effective": (r"reads /\ reports = attempts", "reads", "Effective", 2),
    "zero_denominator": ("d = 0 THEN <<0,0>>", "d = 0 THEN <<0,1>>", "Effective", 2),
    "infer_eligibility": ("eligible |-> Unknown", "eligible |-> Rate(positive,rc)", "Unknowns", 2),
    "invent_invoice": ("invoice |-> NA", "invoice |-> 0", "Unknowns", 2),
}


def witness(kind, test, length=2):
    return f'b.kind = "{kind}" /\\ {test}', length


PROBES = {
    **{f"Tight_{card}": witness("price", f'b.card = "{card}" /\\ b.cost = b.peak')
       for card in ("v1", "base", "write", "read")},
    "RoundTogether": witness("price", r'b.card = "write" /\ b.read = 1 /\ b.write = 1 /\ b.ordinary = 0 /\ b.output = 0 /\ b.cost = 3'),
    "NoV1Checkpoint": witness("flow", r'b.card = "v1" /\ b.ask /\ b.gate = "ok" /\ ~b.admitted'),
    "Explicit": witness("flow", r'b.ask /\ b.checkpoint /\ b.pc = "reserve"'),
    "UnconfirmedIntent": witness("flow", r'b.pc = "inspect" /\ b.held = 7 /\ ~b.intent /\ b.sent = 0', 4),
    "ExpiredLate": witness("flow", r'b.guard = "expired" /\ b.intent /\ b.held = 7 /\ b.sent = 0', 5),
    "ImplicitHit": witness("flow", r'~b.ask /\ b.reply = "mixed" /\ b.action /\ b.input = 3 /\ b.cost = 5', 7),
    "ExplicitWrite": witness("flow", r'b.checkpoint /\ b.reply = "write" /\ b.action', 7),
    "InvalidCharged": witness("flow", r'b.reply = "badTool" /\ b.status = "ok" /\ ~b.pending /\ ~b.action /\ b.spent > b.before', 7),
    "UnknownExtra": witness("flow", r'b.reply = "extra" /\ b.action', 7),
    "OldWithoutCounters": witness("flow", r'b.card = "v1" /\ b.reply = "absent" /\ b.action', 7),
    "OldPositive": witness("flow", r'b.card = "v1" /\ b.reply = "mixed" /\ b.known /\ b.cost = 0 /\ b.held = 6', 6),
    **{f"Keep_{fault}": witness("flow", f'b.reply = "{fault}" /\\ b.held = 7 /\\ b.pending /\\ b.pc = "inspect"', 6)
       for fault in ("oldSum", "readOnly", "writeOnly", "absent", "overInput", "lost", "denied")},
    "LedgerLost": witness("flow", r'b.status = "ledgerLost" /\ b.held = 7 /\ b.pending', 7),
    "TaskLost": witness("flow", r'b.status = "taskLost" /\ b.held = 0 /\ b.pending /\ ~b.action', 7),
    "ReplyLost": witness("flow", r'b.status = "ackLost" /\ b.held = 0 /\ ~b.pending /\ ~b.action', 7),
    "PreventRetry": witness("flow", r'b.user = "same" /\ b.status = "ok" /\ ~b.next', 8),
    "FutureNew": witness("flow", r'b.user = "new" /\ b.status = "taskLost" /\ b.pending /\ b.next', 8),
    "StillHeld": witness("flow", r'b.user = "new" /\ b.reply = "lost" /\ b.held = 7 /\ ~b.next', 7),
    "HistoricalV1": witness("replay", r'b.card = "v1" /\ b.valid /\ b.aggregate'),
    "HistoricalV2": witness("replay", r'b.card = "base" /\ b.defect = "oldDetail" /\ b.valid /\ ~b.aggregate'),
    "NoHistoricalV2Fallback": witness("replay", r'b.card = "base" /\ b.defect = "archive" /\ ~b.valid'),
    "EqualCostSwap": witness("replay", r'b.card = "base" /\ b.defect = "swap" /\ ~b.valid'),
    "IncompleteTurns": witness("view", r'b.x = "hit" /\ b.y = "lost" /\ b.cached = 2 /\ b.coverage = <<1,2>> /\ b.effective = Unknown'),
    "ObservedSubset": witness("view", r'b.x = "hit" /\ b.y = "unknown" /\ b.share = <<2,4>> /\ b.cached = NA'),
    "WriteOnly": witness("view", r'b.x = "write" /\ b.y = "empty" /\ b.written = 1 /\ b.ordinary = NA /\ b.cached = NA'),
    "ReadOnly": witness("view", r'b.x = "read" /\ b.y = "empty" /\ b.new = 1 /\ b.ordinary = NA /\ b.written = NA'),
    "DistinctRates": witness("view", r'b.x = "hit" /\ b.y = "miss" /\ b.incidence = <<1,2>> /\ b.share = <<2,8>> /\ b.new = 6 /\ b.ordinary = 4'),
    "OldTotals": witness("view", r'b.x = "old" /\ b.y = "empty" /\ b.reports = 1 /\ b.written = NA /\ b.cached = NA'),
    "NoInput": witness("view", r'b.x = "zero" /\ b.y = "empty" /\ b.cached = 0 /\ b.effective = Unknown'),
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
        raise ValueError("Incomplete or inconsistent Bedrock budget evidence")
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

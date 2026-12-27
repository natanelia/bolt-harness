"""Matched-trial settings and usage. Never infer a provider hit from a local cache key."""
from collections import Counter
from . import plan
from .records import digest, flag, integer, need, obj


def controls(common, arm, task, cache, cache_scope, repeat):
    """Canonical observed settings. Supply actual inputs independently of assignment."""
    return {**common, **arm, **{k: task[k] for k in plan.BUDGETS},
            "task": digest(task), "cache": cache, "cache_scope": cache_scope, "repeat": repeat}


def mismatches(observed, design, assignment, task):
    expected = controls(design["control"], design["arms"][assignment["arm"]], task,
                        assignment["cache"], assignment["cache_scope"], assignment["repeat"])
    if observed is None:
        return ["missing.observed"]
    obj(observed, " ".join(expected), "observed settings")
    differences = []
    for key, expected_value in expected.items():
        value = observed[key]
        if value is None:
            differences.append("missing." + key)
            continue
        if key == "cache":
            need(value in plan.CACHES, "Unknown cache treatment")
        elif key == "cache_scope":
            # A scope label is half an assignment digest, never a credential.
            need(isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value),
                 "Invalid cache partition")
        elif key == "repeat":
            integer(value, key, 1, 100)
        else:
            plan.setting(key, value)
        if value != expected_value:
            differences.append("changed." + key)
    return sorted(differences)


def observe(charge, stats):
    """A model attempt is one line. Cache and reasoning are subsets of its tokens."""
    cost, basis = charge["microusd"], charge["basis"]
    need(basis in ("billed", "documented_zero", "estimate", "unknown"), "Unknown charge provenance")
    need((cost is None) == (basis == "unknown"), "Declare unknown charges explicitly")
    need(basis != "documented_zero" or cost == 0, "A documented zero must be zero")
    stats[basis + "_lines"] += 1
    if basis in ("estimate", "billed"):
        stats[basis + "_microusd"] += cost
    call = charge["call"]
    if call is None:
        need(charge["input"] == charge["output"] == 0, "Only a model call can report token use")
        return
    obj(call, "cached_input cache_write reasoning sent_bytes eligible prefix", "provider observation")
    stats["attempts"] += 1
    # Local byte stability is a different observation from provider reuse.
    prefix = call["prefix"]
    need(prefix in (None, "same", "changed", "ineligible"), "Invalid local prefix observation")
    if prefix is not None:
        stats["prefix_reports"] += 1
        stats["prefix_eligible"] += int(prefix != "ineligible")
        stats["prefix_equal"] += int(prefix == "same")
    for key in ("cached_input", "cache_write", "reasoning", "sent_bytes"):
        if call[key] is not None:
            integer(call[key], key)
            stats[key] += call[key]
            stats[key + "_reports"] += 1
    read, write, reasoning = call["cached_input"], call["cache_write"], call["reasoning"]
    if charge["input"] is not None:
        need((read or 0) + (write or 0) <= charge["input"], "Cache components exceed input")
    if reasoning is not None and charge["output"] is not None:
        need(reasoning <= charge["output"], "Reasoning exceeds output")
    if read is not None:
        stats["positive_reads"] += int(read > 0)
        if charge["input"] is not None:
            stats["covered_input"] += charge["input"]
            stats["covered_reads"] += read
            stats["covered_calls"] += 1
    if call["eligible"] is not None:
        eligible = flag(call["eligible"], "independently established eligibility")
        stats["eligibility_reports"] += 1
        stats["eligible"] += int(eligible)
        if eligible and read is not None:
            stats["eligible_reports"] += 1
            stats["eligible_hits"] += int(read > 0)


def summarize(rows):
    """Aggregate counters first. The percentage of a tiny call must not dominate a large one."""
    tally = Counter()
    missing = 0
    for row in rows:
        if row["usage"] is None:
            missing += 1
        else:
            tally.update(row["usage"])

    def ratio(numerator, denominator):
        return tally[numerator] / tally[denominator] if tally[denominator] else None

    attempts = tally["attempts"]
    eligibility_complete = (not missing and tally["eligibility_reports"] == attempts
                            and tally["eligible_reports"] == tally["eligible"])
    usage = {key: tally[key] for key in (
        "positive_reads", "covered_input", "covered_reads", "covered_calls",
        "prefix_reports", "prefix_eligible", "prefix_equal",
        "eligibility_reports", "eligible", "eligible_reports", "eligible_hits",
        "estimate_lines", "estimate_microusd", "billed_lines", "billed_microusd",
        "documented_zero_lines", "unknown_lines")}
    for key in ("sent_bytes", "cached_input", "cache_write", "reasoning"):
        reports = tally[key + "_reports"]
        usage[key] = tally[key] if reports else None
        usage[key + "_reports"] = reports
    usage.update(missing_ledgers=missing, observed_attempts=attempts,
                 attempts=None if missing else attempts,
                 local_prefix_equality=(ratio("prefix_equal", "prefix_eligible")
                                        if not missing and tally["prefix_reports"] == attempts else None),
                 cached_input_share=ratio("covered_reads", "covered_input"),
                 reporting_hit_rate=ratio("positive_reads", "cached_input_reports"),
                 reporting_coverage=None if missing else ratio("cached_input_reports", "attempts"),
                 eligible_hit_rate=ratio("eligible_hits", "eligible") if eligibility_complete else None)
    return usage

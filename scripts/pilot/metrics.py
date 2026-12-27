"""Observed outcomes and totals, without inference about a new population."""
from collections import Counter, defaultdict
from . import plan, telemetry
from .outcomes import score, total
from .records import digest, need


def percentile(values, percent):
    return None if None in values else sorted(values)[(len(values) * percent + 99) // 100 - 1]


def divide(numerator, count):
    return None if numerator is None or not count else numerator / count


def aggregate(rows):
    n = len(rows)
    need(n > 0, "Empty trial group")
    def add(key):
        return total(row[key] for row in rows)
    successes = add("qualified")
    elapsed = [r["elapsed_ms"] for r in rows]
    amounts = {key: add(key) for key in ("cost", "tokens", "input_tokens", "output_tokens",
                                      "review_ms", "rework_ms", "loss_ms", "elapsed_ms", "corrections")}
    per_qualified = {key: divide(value, successes) for key, value in amounts.items()}
    metrics = {k: per_qualified[k] for k in ("cost", "tokens")}
    unavailable = Counter(r["unavailable"] for r in rows if r["unavailable"])
    metrics.update(loss_ms=divide(amounts["loss_ms"], n), review_ms=divide(amounts["review_ms"], n),
                   quality=None if unavailable else successes / n, peak_kib=divide(add("peak_kib"), n),
                   p95_ms=percentile(elapsed, 95))
    counts = {k: add(k) for k in ("accepted", "qualified", "false_green", "wrong_accept", "safety_issue",
                                  "complete", "matched", "repaired", "regressed_during_run", "followup_pending")}
    counts.update(n=n, regressions=sum(r["regression"] is True for r in rows),
                  attempted=n - sum(unavailable.values()), missing_cost=sum(r["cost"] is None for r in rows),
                  missing_elapsed=sum(r["elapsed_ms"] is None for r in rows),
                  missing_review=sum(r["review_ms"] is None for r in rows),
                  missing_corrections=sum(r["corrections"] is None for r in rows),
                  missing_tokens=sum(r["tokens"] is None for r in rows),
                  missing_memory=sum(r["peak_kib"] is None for r in rows))
    first = [r for r in rows if r["first_correct_ms"] is not None]
    return dict(metrics=metrics, counts=counts, totals=amounts, per_qualified=per_qualified,
                usage=telemetry.summarize(rows), unavailable=dict(unavailable),
                mismatches=dict(Counter(k for r in rows for k in r["mismatches"])),
                peak_max_kib=None if counts["missing_memory"] else max(r["peak_kib"] for r in rows),
                families=len({r["family"] for r in rows}), tasks=len({r["task"] for r in rows}),
                terminals=dict(Counter(r["terminal"] for r in rows)), p50_ms=percentile(elapsed, 50),
                treatments=dict(Counter(r["treatment"] for r in rows)),
                matched_share=sum(r["treatment"] == "matched" for r in rows) / n
                if not unavailable and rows[0]["arm"] == "bolt" else None,
                review_minutes=divide(amounts["review_ms"], 60_000),
                first_correct=dict(n=len(first), p50_ms=percentile([r["first_correct_ms"] for r in first], 50)
                                   if first else None, **{k: total(r[k] for r in first) if first else None
                                   for k in ("after_correct_ms", "after_correct_cost", "after_correct_tokens")}))


def report(registration, runs, grading, reviews):
    rows = score(registration, runs, grading, reviews)
    groups = defaultdict(list)
    for row in rows:
        for intent in ("all", row["intent"]):
            for cache in ("all", row["cache"]):
                groups[(row["arm"], intent, cache)].append(row)
    design = registration["plan"]
    comparison = "paired" if all(row["matched"] for row in rows) else "whole_product_only"
    if any(row["unavailable"] for row in rows):
        comparison = "unavailable"
    return dict(schema="bolt.scored/1", phase=design["phase"], registration=registration["identity"],
                comparator=plan.comparator(design), comparison=comparison, protocol=plan.protocol(design),
                control=design["control"], arms=design["arms"], series=registration.get("series"),
                inputs=digest([runs, grading, reviews]), rows=rows,
                groups=[dict(arm=arm, intent=intent, cache=cache, **aggregate(group))
                        for (arm, intent, cache), group in sorted(groups.items())])

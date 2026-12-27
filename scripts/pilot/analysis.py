"""Offline one-sided paired comparisons with whole-repository resampling."""
from collections import Counter, defaultdict
from math import ceil, floor, isclose, sqrt
import random
from statistics import NormalDist, pstdev

from . import metrics, plan
from .plan import DECISIONS, DRAWS, MEASURES, METHOD, POWER
from .records import digest, integer, need

ALPHA = 0.05 / DECISIONS
# A conservative study-design convention, independent of the pilot data.
MIN_FAMILIES = 30


class Population:
    """Precompute family totals once. The latency quantile uses weighted ranks."""
    def __init__(self, rows, include_review=False):
        self.families = sorted({r["family"] for r in rows})
        self.data = {}
        self.latencies = {}
        for arm in sorted({r["arm"] for r in rows}):
            buckets = defaultdict(list)
            latency = []
            for row in rows:
                if row["arm"] == arm:
                    buckets[row["family"]].append(row)
                    latency.append((row["elapsed_ms"], row["family"]))
            self.latencies[arm] = sorted(latency, reverse=True)
            self.data[arm] = {family: (
                len(group), sum(r["qualified"] for r in group), sum(r["cost"] for r in group),
                sum(r["tokens"] for r in group),
                sum(r["loss_ms"] + (r["review_ms"] + r["rework_ms"] if include_review else 0) for r in group),
                sum(r["review_ms"] for r in group), sum(r["peak_kib"] for r in group)
            ) for family, group in buckets.items()}

    def sample(self, weights):
        results = {}
        for arm, data in self.data.items():
            n = successes = cost = tokens = loss = review = peak = 0
            for family, times in weights.items():
                size, count, usd, units, elapsed, feedback, memory = data[family]
                n += times * size
                successes += times * count
                cost += times * usd
                tokens += times * units
                loss += times * elapsed
                review += times * feedback
                peak += times * memory
            # Number of readings strictly above the nearest-rank p95 position.
            tail = n // 20
            for p95, family in self.latencies[arm]:
                tail -= weights.get(family, 0)
                if tail < 0:
                    break
            results[arm] = dict(quality=successes / n, cost=metrics.divide(cost, successes),
                                tokens=metrics.divide(tokens, successes), loss_ms=loss / n,
                                review_ms=review / n, peak_kib=peak / n, p95_ms=p95)
        return results


def specify(design, control, key, reference):
    if key == "quality":
        return dict(control=control, key=key, mode="difference", side="lower",
                    threshold=0.03 if design["goal"] == "quality" else -0.02, strict=True)
    primary = design["primary"] == key
    limit = design["absolute_limits"][key]
    if reference is not None and reference <= limit["floor"]:
        # Absolute limits can protect a secondary measure, never prove speedup.
        return dict(control=control, key=key, mode="absolute", side="upper",
                    threshold=None if primary else limit["allowance"], strict=False)
    threshold = 1.05
    if primary:
        threshold = 0.1 if design["goal"] == "tenfold" else 0.85
    return dict(control=control, key=key, mode="ratio", side="upper", threshold=threshold,
                strict=primary and design["goal"] != "tenfold")


def contrast(sample, spec, limits):
    key = spec["key"]
    value, baseline = sample["bolt"][key], sample[spec["control"]][key]
    if value is None or baseline is None:
        return None
    if spec["mode"] == "ratio":
        return value / baseline if baseline > limits[key]["floor"] else None
    return value - baseline


def passes(spec, bound):
    if bound is None or spec["threshold"] is None:
        return False
    if spec["strict"] and isclose(bound, spec["threshold"], rel_tol=1e-14, abs_tol=1e-15):
        return False
    if spec["side"] == "lower":
        return bound > spec["threshold"]
    if spec["strict"]:
        return bound < spec["threshold"]
    return bound <= spec["threshold"]


def summarize(spec, point, samples, families, *, decisions=DECISIONS):
    bad = samples.count(None)
    summary = dict(**spec, point=point, invalid_draws=bad, bound=None, passed=False,
                   required_families=None, standard_error=None, uncertainty="unavailable")
    if bad or point is None or spec["threshold"] is None:
        return summary
    samples.sort()
    if samples[0] == samples[-1]:
        summary["uncertainty"] = "no_observed_variation"
        return summary
    # Round outwards at the one-sided Bonferroni tail. No failed replicate is dropped.
    alpha = 0.05 / decisions
    tail = max(0, floor(len(samples) * alpha) - 1)
    bound = samples[tail] if spec["side"] == "lower" else samples[-1 - tail]
    deviation = pstdev(samples) * sqrt(families / (families - 1))
    summary.update(bound=bound, passed=passes(spec, bound), standard_error=deviation,
                   uncertainty="pilot_estimate" if families < MIN_FAMILIES else "estimated")
    margin = point - spec["threshold"] if spec["side"] == "lower" else spec["threshold"] - point
    if margin > 0 and deviation > 0:
        # Normal planning approximation. The same effect is assumed on fresh
        # families. Union bounds cover both decision error and design power.
        normal = NormalDist()
        z = normal.inv_cdf(1 - alpha) + normal.inv_cdf(1 - (1 - POWER) / decisions)
        summary["required_families"] = max(MIN_FAMILIES, ceil(families * (z * deviation / margin) ** 2))
    return summary


def intervals(design, rows, seed, draws, *, decisions=DECISIONS):
    data = Population(rows, design["goal"] == "tenfold" and design["primary"] == "loss_ms")
    need(set(data.data) == set(plan.arms(design)), "Observed arms differ from registration")
    observed = data.sample(Counter(data.families))
    specs = [specify(design, arm, key, observed[arm][key]) for arm, key in plan.comparisons(design)]
    limits = design["absolute_limits"]
    points = [contrast(observed, spec, limits) for spec in specs]
    distributions = [[] for _ in specs]
    rng = random.Random(int(seed, 16))
    for _ in range(draws):
        # Draw an entire family every time. Never sample an arm, task, cache,
        # failed trial or repeated run separately from its paired observations.
        weights = Counter(rng.choices(data.families, k=len(data.families)))
        sample = data.sample(weights)
        for spec, values in zip(specs, distributions):
            values.append(contrast(sample, spec, limits))
    return [summarize(spec, point, values, len(data.families), decisions=decisions)
            for spec, point, values in zip(specs, points, distributions)]


def eligibility(rows, design):
    reasons = []
    if any(r["unavailable"] for r in rows):
        reasons.append("unavailable_assignments")
    if any(not r["matched"] and not r["unavailable"] for r in rows):
        reasons.append("whole_product_only")
    if any(not r["complete"] for r in rows):
        reasons.append("incomplete_observation_or_followup")
    if any(r["safety_issue"] or r["false_green"] for r in rows):
        reasons.append("safety_incident_or_false_green")
    if any(r["wrong_accept"] or r["regression"] for r in rows):
        reasons.append("independent_review_required")
    if any(not r["full_accounting"] for r in rows):
        if design["goal"] == "tenfold":
            reasons.append("tenfold_accounting_incomplete")
        elif plan.matched(design):
            reasons.append("accounting_categories_missing")
    return reasons


def previous(registration, priors, forecast):
    design = registration["plan"]
    plan.check_prior(design, priors, registration.get("series"))
    need(registration["predecessors"] == [p["identity"] for p in priors],
         "Supply the registered predecessors in the same order")
    if forecast is None:
        need("forecast" not in registration, "Missing registered development forecast")
        return None
    need(isinstance(forecast, dict) and digest(forecast) == registration.get("forecast"),
         "The pilot forecast differs from registration")
    plan.check_forecast(forecast, design, priors, registration.get("series"))
    if forecast.get("required_families") is None or forecast["blocks"] != ["development_only"]:
        return None
    checks = forecast["checks"]
    need(len(checks) == DECISIONS and all(isinstance(c, dict) for c in checks), "Incomplete pilot comparisons")
    counts = [integer(c["required_families"], "pilot size", MIN_FAMILIES, 10**50) for c in checks]
    need(max(counts) == forecast["required_families"], "Pilot size differs from the registered estimate")
    return max(counts)


def assess(registration, runs, grades, reviews, priors=(), forecast=None, *, draws=None):
    report = metrics.report(registration, runs, grades, reviews)
    design = registration["plan"]
    expected = previous(registration, priors, forecast)
    rows = report["rows"]
    families = Counter(r["family"] for r in rows)
    effective = len(rows) ** 2 / sum(n*n for n in families.values())
    seed = digest([METHOD, registration["seed"]])
    blocks = eligibility(rows, design)
    studies = len(registration.get("series", [design]))
    decisions = DECISIONS * studies
    # Preserve the number of draws in each protected tail when more models
    # or harnesses share the error and power budgets.
    if draws is None:
        draws = DRAWS * studies
    elif draws != DRAWS * studies:
        blocks.append("method_testing_only")
    checks = []
    if not blocks or blocks == ["method_testing_only"]:
        checks = intervals(design, rows, seed, draws, decisions=decisions)
    if not checks or any(c["bound"] is None for c in checks):
        blocks.append("uncertainty_unavailable")
    required = None
    if checks and all(c["required_families"] is not None for c in checks):
        required = max(c["required_families"] for c in checks)
    if design["phase"] == "confirmation":
        if expected is None:
            blocks.append("no_registered_power_estimate")
        elif effective < expected:
            blocks.append("too_few_independent_families")
        elif any(c["mode"] != prior["mode"] or c["key"] != prior["key"] or c["control"] != prior["control"]
                 for c, prior in zip(checks, forecast["checks"])):
            blocks.append("near_zero_regime_changed")
        if not checks or not all(c["passed"] for c in checks):
            blocks.append("protected_threshold_not_met")
    else:
        blocks.append(design["phase"] + "_only")
    return dict(schema="bolt.analysis/1", method=METHOD, phase=design["phase"], goal=design["goal"],
                comparator=report["comparator"], comparison=report["comparison"], series=report["series"],
                control=report["control"], arms=report["arms"], experiment=design["experiment"],
                groups=[g for g in report["groups"] if g["intent"] == g["cache"] == "all"],
                primary=design["primary"], registration=registration["identity"], inputs=report["inputs"],
                protocol=plan.protocol(design), families=len(families), effective_families=effective,
                draws=draws, seed=seed, one_sided_alpha=0.05 / decisions, familywise_alpha=0.05,
                power_target=POWER, decisions=decisions, required_families=required,
                registered_requirement=expected, checks=checks, blocks=blocks,
                matched_share=next(g["matched_share"] for g in report["groups"] if
                                   (g["arm"], g["intent"], g["cache"]) == ("bolt", "all", "all")),
                result="experimental" if blocks else "eligible_for_human_review")

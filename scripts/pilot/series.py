"""Audit a predeclared set of model comparisons without pooling across models."""
from . import analysis, metrics, plan
from .records import need


def audit(studies):
    """Consume one private study at a time, keeping only summaries and identities."""
    declared = phase = None
    experiments, scopes, bills = set(), set(), set()
    collected = {}
    for registration, runs, grades, reviews in studies:
        design = plan.check(registration)
        need(plan.matched(design), "A series requires matched designs")
        if declared is None:
            declared, phase = registration["series"], design["phase"]
        need(declared == registration["series"] and phase == design["phase"],
             "Combinations of harnesses, models or study phases differ")
        key = plan.protocol(design)
        need(key not in collected and design["experiment"] not in experiments, "Duplicate study")
        experiments.add(design["experiment"])
        report = metrics.report(registration, runs, grades, reviews)
        for assignment, run in zip(registration["samples"], runs):
            scope = assignment["cache_scope"]
            need(scope not in scopes, "Cache partition repeated across studies")
            scopes.add(scope)
            for charge in run.get("charges") or ():
                need(charge["id"] not in bills, "Charge repeated across studies")
                bills.add(charge["id"])
        collected[key] = dict(experiment=design["experiment"], registration=registration["identity"],
                              inputs=report["inputs"], control=report["control"], arms=report["arms"],
                              comparison=report["comparison"], blocks=analysis.eligibility(report["rows"], design),
                              groups=[g for g in report["groups"] if g["intent"] == g["cache"] == "all"])
    need(declared, "Supply at least one study")
    rows = [dict(**entry, **collected.get(entry["protocol"], dict(comparison="not_supplied",
                                                                  blocks=["missing_study"], groups=[])))
            for entry in declared]
    decisions = analysis.DECISIONS * len(rows)
    return dict(schema="bolt.pilot-series/1", phase=phase, studies=rows, decisions=decisions,
                one_sided_alpha=0.05 / decisions, power_target=analysis.POWER,
                collected=len(collected), planned=len(rows),
                paired=sum(r["comparison"] == "paired" for r in rows),
                result="descriptive_only")

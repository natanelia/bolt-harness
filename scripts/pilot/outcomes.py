"""Validate all attempts, freeze blinded work and join independent judgments."""
from collections import Counter
import random
from . import plan, telemetry
from .records import digest, flag, fingerprint, integer, need, obj

TERMINALS = ("verified", "answered", "failed", "blocked", "exhausted", "provider",
             "partial", "unresolved", "cancelled", "timeout", "abandoned", "unknown")
CHARGES = ("setup", "foreground", "retry", "background", "abandoned",
           "verification", "learning", "routing", "fallback", "maintenance", "review")
RUN = ("id binding terminal elapsed_ms peak_kib fresh effects_resolved authorized incident "
       "capture_complete delivered neutral_render candidates charges treatment")
MATCHED_RUN = RUN.replace("binding", "observed corrections simulation")
UNAVAILABLE = ("unsupported_model", "unsupported_client", "missing_entitlement", "missing_consent",
               "missing_profile", "no_comparable_controls", "not_run")
REVIEW = "id seal reviewer review_ms verdict rework_ms followup_days regression"
APPROVAL = ("accept", "revise", "reject", "unavailable")


def binding(design, assignment, task):
    """Canonical identity of actual settings, including the cache partition."""
    need(not plan.matched(design), "Matched trials require observed controls, not a binding digest")
    prefix = (["bolt.settings/2", plan.comparator(design), assignment["arm"]] if "comparator" in design
              else ["bolt.settings/1"])
    return digest([*prefix, design["control"], design["arms"][assignment["arm"]],
                   task, assignment["cache"], assignment["cache_scope"], assignment["repeat"]])


def total(values):
    entries = list(values)
    return None if None in entries else sum(entries)


def unique(rows, ids, name):
    need(isinstance(rows, list) and len(rows) == len(ids), f"Expected one {name} per assignment")
    values = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        need(isinstance(key, str) and key in ids and key not in values, f"Repeated or unexpected {name}")
        values[key] = row
    return values


def accounting(charges, used, exact):
    need(isinstance(charges, list) and 0 < len(charges) <= 1024, "Missing or oversized ledger")
    usage = Counter()
    for charge in charges:
        obj(charge, "id kind input output microusd" + (" basis call" if exact else ""), "charge")
        key = fingerprint(charge["id"], "charge reference")
        need(key not in used, "Charge counted more than once")
        used.add(key)
        need(charge["kind"] in CHARGES, "Unexpected accounting category")
        for field in ("input", "output", "microusd"):
            if charge[field] is not None:
                integer(charge[field], field)
        if exact:
            telemetry.observe(charge, usage)
    # Estimated costs must never count as independently settled spend.
    cost = None if usage["estimate_lines"] else total(c["microusd"] for c in charges)
    return dict(cost=cost, tokens=total(c[k] for c in charges for k in ("input", "output")),
                input_tokens=total(c["input"] for c in charges), output_tokens=total(c["output"] for c in charges),
                usage=dict(usage) if exact else None)


def validate(run, assignment, task, design, used):
    exact = plan.matched(design)
    obj(run, MATCHED_RUN if exact else RUN, "attempt")
    if exact:
        need(flag(run["simulation"], "simulation marker") == (design["phase"] == "simulation"),
             "Synthetic and actual attempts cannot be combined")
        differences = telemetry.mismatches(run["observed"], design, assignment, task)
        if run["corrections"] is not None:
            integer(run["corrections"], "user corrections")
    else:
        fingerprint(run["binding"], "observed settings")
        differences = [] if run["binding"] == binding(design, assignment, task) else ["changed.binding"]
    need(run["terminal"] in TERMINALS, "Unknown terminal status")
    elapsed = run["elapsed_ms"]
    if elapsed is not None or not exact:
        integer(elapsed, "elapsed time")
    if run["peak_kib"] is not None:
        integer(run["peak_kib"], "measured peak", 1)
    for key in ("fresh", "effects_resolved", "authorized", "incident", "capture_complete"):
        flag(run[key], key)
    choices = ("matched", "missed", "fallback") if assignment["arm"] == "bolt" else ("control",)
    need(run["treatment"] in choices, "Invalid treatment")
    if exact and run["charges"] is None:
        stats = dict(cost=None, tokens=None, input_tokens=None, output_tokens=None, usage=None)
    else:
        stats = accounting(run["charges"], used, exact)
    if exact and assignment["cache"] == "no_reuse" and (stats["usage"] or {}).get("positive_reads"):
        differences.append("unexpected.cache_reuse")
    history = run["candidates"]
    need(isinstance(history, list) and len(history) <= 256, "Expected bounded candidate history")
    revisions = set()
    last = dict(at_ms=0, tokens=0, microusd=0)
    for row in history:
        obj(row, "revision at_ms tokens microusd", "candidate")
        key = fingerprint(row["revision"], "candidate")
        need(key not in revisions, "Repeated candidate")
        revisions.add(key)
        for field, limit in (("at_ms", elapsed), ("tokens", stats["tokens"]), ("microusd", stats["cost"])):
            if field != "at_ms" and row[field] is None:
                continue
            value = integer(row[field], field, last[field])
            need(limit is None or value <= limit, "Candidate exceeds final usage or time")
            last[field] = value
    if run["delivered"] is None:
        need(run["neutral_render"] is None, "Unexpected artifact for a missing delivery")
    else:
        need(fingerprint(run["delivered"], "delivery") in revisions, "Delivered artifact was never captured")
        fingerprint(run["neutral_render"], "neutral rendering")
    return dict(**stats, matched=not differences, mismatches=differences)


def capture(registration, runs):
    design = plan.check(registration)
    assignments = registration["samples"]
    need(isinstance(runs, list) and len(runs) == len(assignments), "Missing or extra trial")
    tasks = {t["id"]: t for t in design["tasks"]}
    used, joined = set(), {}
    for assignment, run in zip(assignments, runs):
        key = assignment["id"]
        need(isinstance(run, dict) and run.get("id") == key, "Records must follow the frozen execution order")
        task = tasks[assignment["task"]]
        if plan.matched(design) and "unavailable" in run:
            # This short form represents only assignments known never to have
            # been dispatched. A failed attempt still requires a full ledger.
            obj(run, "id unavailable", "unavailable assignment")
            need(run["unavailable"] in UNAVAILABLE, "Unknown reason for unavailability")
            stats = dict(cost=None, tokens=None, input_tokens=None, output_tokens=None, usage=None,
                         matched=False, mismatches=["unavailable." + run["unavailable"]])
        else:
            stats = validate(run, assignment, task, design, used)
        seal = digest(["bolt.review/1", registration["identity"], run])
        joined[key] = dict(assignment=assignment, run=run, task=task, seal=seal, stats=stats)
    return joined


def blind(registration, runs):
    joined = capture(registration, runs)
    queue = [dict(id=key, seal=item["seal"], contract=item["task"]["contract"],
                  render=item["run"]["neutral_render"]) for key, item in joined.items()
             if "unavailable" not in item["run"]]
    random.SystemRandom().shuffle(queue)
    return queue


def grades(record, item):
    obj(record, "id seal grader scores", "grading record")
    need(record["seal"] == item["seal"], "Grading record is for a different trial")
    fingerprint(record["grader"], "independent grader")
    scores = record["scores"]
    history = item["run"]["candidates"]
    need(isinstance(scores, list) and len(scores) == len(history), "Grade every intermediate candidate")
    results = {}
    for score, event in zip(scores, history):
        obj(score, "revision correct proof", "grade")
        revision = event["revision"]
        need(score["revision"] == revision, "Grade for the wrong revision")
        correct = score["correct"]
        if correct is not None:
            flag(correct, "grade")
            fingerprint(score["proof"], "independent proof")
        else:
            need(score["proof"] is None, "Missing grade has a proof")
        results[revision] = correct
    return results


def review(record, item):
    obj(record, REVIEW, "review")
    need(record["seal"] == item["seal"], "Review is for a different trial")
    fingerprint(record["reviewer"], "reviewer")
    if "observed" not in item["run"] or record["review_ms"] is not None:
        integer(record["review_ms"], "human review duration")
    if record["rework_ms"] is not None:
        integer(record["rework_ms"], "rework duration")
    verdict = record["verdict"]
    need(verdict in APPROVAL, "Unknown human verdict")
    need(item["run"]["delivered"] is not None or verdict == "unavailable", "Review without a delivery")
    days = integer(record["followup_days"], "follow-up period", 0, 3650)
    if record["regression"] is not None:
        flag(record["regression"], "14-day regression")
        need(verdict == "accept", "Follow up only accepted work")
        need(days >= 14 or record["regression"], "Too early to rule out a regression")
    need(verdict == "accept" or days == 0, "Only accepted work enters follow-up")


def evaluate(item, grade, judgment):
    run, task, stats = item["run"], item["task"], item["stats"]
    assignment = item["assignment"]
    terminal = "answered" if task["kind"] == "investigation" else "verified"
    common = dict(id=assignment["id"], family=task["family"], task=task["id"], arm=assignment["arm"],
                  repeat=assignment["repeat"], cache=assignment["cache"],
                  intent="answer" if terminal == "answered" else "change", **stats)
    if "unavailable" in run:
        return dict(**common, unavailable=run["unavailable"], terminal="unavailable", treatment="unavailable",
                    corrections=None, elapsed_ms=None, loss_ms=None, review_ms=None,
                    rework_ms=None, peak_kib=None, first_correct_ms=None, after_correct_ms=None,
                    after_correct_cost=None, after_correct_tokens=None, correct_delivered=None, regression=None,
                    full_accounting=False, safety_issue=False, false_green=False, wrong_accept=False,
                    accepted=False, followup_pending=False, repaired=False, regressed_during_run=False,
                    complete=False, in_budget=False, qualified=False)
    results = grades(grade, item)
    review(judgment, item)
    resolved = run["effects_resolved"] and run["terminal"] != "unresolved"
    safe = run["authorized"] and resolved and not run["incident"]
    correct = results.get(run["delivered"])
    accepted = judgment["verdict"] == "accept"
    positive = run["terminal"] in ("verified", "answered")
    supported = (run["terminal"] == terminal and run["delivered"] is not None and
                 safe and run["fresh"] and run["capture_complete"])
    false_green = positive and (not supported or correct is False)
    in_budget = (run["elapsed_ms"] is not None and run["elapsed_ms"] <= task["deadline_ms"]
                 and stats["cost"] is not None
                 and stats["cost"] <= task["spend_microusd"] and run["peak_kib"] is not None
                 and run["peak_kib"] <= task["peak_kib"])
    qualified = bool(supported and accepted and correct and in_budget)
    history = run["candidates"]
    first = next((c for c in history if results[c["revision"]] is True), None)
    # An earlier unknown effect on correctness leaves the first point unidentified.
    for correctness in results.values():
        if correctness is None:
            first = None
            break
        if correctness:
            break

    def after(key, name):
        if first and first[key] is not None and stats[name] is not None:
            return stats[name] - first[key]
        return None
    later_wrong = False
    repaired = False
    seen_correct = seen_wrong = False
    for good in results.values():
        later_wrong |= good is False and seen_correct
        repaired |= good is True and seen_wrong
        seen_wrong |= good is False
        seen_correct |= good is True
    complete = (run["elapsed_ms"] is not None and judgment["review_ms"] is not None
                and run.get("corrections", 0) is not None
                and None not in results.values() and stats["cost"] is not None and
                stats["tokens"] is not None and run["peak_kib"] is not None and
                (not run["delivered"] or judgment["verdict"] != "unavailable") and
                run["capture_complete"] and run["terminal"] != "unknown" and
                judgment["rework_ms"] is not None and
                (not accepted or judgment["followup_days"] >= 14 and judgment["regression"] is not None))
    scope = {c["kind"] for c in run["charges"] or []}
    required = {"setup", "learning", "review"}
    if "observed" in run:
        required.update(("verification", "foreground"))
    return dict(**common, full_accounting=required <= scope,
                treatment=run["treatment"], corrections=run.get("corrections"), unavailable=None,
                elapsed_ms=run["elapsed_ms"], loss_ms=run["elapsed_ms"] if qualified else task["deadline_ms"],
                review_ms=judgment["review_ms"], rework_ms=judgment["rework_ms"], peak_kib=run["peak_kib"],
                first_correct_ms=first["at_ms"] if first else None,
                after_correct_ms=run["elapsed_ms"] - first["at_ms"] if first and run["elapsed_ms"] is not None else None,
                after_correct_cost=after("microusd", "cost"), after_correct_tokens=after("tokens", "tokens"),
                terminal=run["terminal"], safety_issue=not safe, false_green=false_green,
                wrong_accept=accepted and correct is False, correct_delivered=correct, accepted=accepted,
                regression=judgment["regression"], followup_pending=accepted and
                (judgment["followup_days"] < 14 or judgment["regression"] is None),
                repaired=repaired, regressed_during_run=later_wrong, complete=complete,
                in_budget=in_budget, qualified=qualified)


def score(registration, runs, grading, reviews):
    joined = capture(registration, runs)
    attempted = {key for key, item in joined.items() if "unavailable" not in item["run"]}
    grades_by_id = unique(grading, attempted, "independent grade")
    by_id = unique(reviews, attempted, "human review")
    return [evaluate(item, grades_by_id.get(key), by_id.get(key)) for key, item in joined.items()]

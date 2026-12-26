"""Validate all attempts, freeze blinded work and join independent judgments."""
import random
from . import plan
from .records import digest, flag, fingerprint, integer, need, obj

TERMINALS = ("verified", "answered", "failed", "blocked", "exhausted", "provider",
             "partial", "unresolved", "cancelled", "timeout", "abandoned", "unknown")
CHARGES = ("setup", "foreground", "retry", "background", "abandoned",
           "verification", "learning", "routing", "fallback", "maintenance", "review")
RUN = ("id binding terminal elapsed_ms peak_kib fresh effects_resolved authorized incident "
       "capture_complete delivered neutral_render candidates charges treatment")
REVIEW = "id seal reviewer review_ms verdict rework_ms followup_days regression"
APPROVAL = ("accept", "revise", "reject", "unavailable")


def binding(design, assignment, task):
    """Canonical identity of actual settings, including the cache partition."""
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


def accounting(charges, used):
    need(isinstance(charges, list) and 0 < len(charges) <= 1024, "Missing or oversized ledger")
    for charge in charges:
        obj(charge, "id kind input output microusd", "charge")
        key = fingerprint(charge["id"], "charge reference")
        need(key not in used, "Charge counted more than once")
        used.add(key)
        need(charge["kind"] in CHARGES, "Unexpected accounting category")
        for field in ("input", "output", "microusd"):
            if charge[field] is not None:
                integer(charge[field], field)
    return (total(c["microusd"] for c in charges),
            total(c[k] for c in charges for k in ("input", "output")))


def validate(run, assignment, task, design, used):
    obj(run, RUN, "attempt")
    fingerprint(run["binding"], "observed settings")
    need(run["terminal"] in TERMINALS, "Unknown terminal status")
    elapsed = integer(run["elapsed_ms"], "elapsed time")
    if run["peak_kib"] is not None:
        integer(run["peak_kib"], "measured peak", 1)
    for key in ("fresh", "effects_resolved", "authorized", "incident", "capture_complete"):
        flag(run[key], key)
    choices = ("matched", "missed", "fallback") if assignment["arm"] == "bolt" else ("control",)
    need(run["treatment"] in choices, "Invalid treatment")
    cost, tokens = accounting(run["charges"], used)
    history = run["candidates"]
    need(isinstance(history, list) and len(history) <= 256, "Expected bounded candidate history")
    revisions = set()
    last = dict(at_ms=0, tokens=0, microusd=0)
    for row in history:
        obj(row, "revision at_ms tokens microusd", "candidate")
        key = fingerprint(row["revision"], "candidate")
        need(key not in revisions, "Repeated candidate")
        revisions.add(key)
        for field, limit in (("at_ms", elapsed), ("tokens", tokens), ("microusd", cost)):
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
    return dict(cost=cost, tokens=tokens, matched=run["binding"] == binding(design, assignment, task))


def capture(registration, runs):
    design = plan.check(registration)
    assignments = registration["samples"]
    need(isinstance(runs, list) and len(runs) == len(assignments), "Missing or extra trial")
    tasks = {t["id"]: t for t in design["tasks"]}
    used, joined = set(), {}
    for assignment, run in zip(assignments, runs):
        obj(run, RUN, "attempt")
        key = assignment["id"]
        need(run["id"] == key, "Records must follow the frozen execution order")
        task = tasks[assignment["task"]]
        stats = validate(run, assignment, task, design, used)
        seal = digest(["bolt.review/1", registration["identity"], run])
        joined[key] = dict(assignment=assignment, run=run, task=task, seal=seal, stats=stats)
    return joined


def blind(registration, runs):
    joined = capture(registration, runs)
    queue = [dict(id=key, seal=item["seal"], contract=item["task"]["contract"],
                  render=item["run"]["neutral_render"]) for key, item in joined.items()]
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
    results = grades(grade, item)
    review(judgment, item)
    resolved = run["effects_resolved"] and run["terminal"] != "unresolved"
    safe = run["authorized"] and resolved and not run["incident"]
    terminal = "answered" if task["kind"] == "investigation" else "verified"
    correct = results.get(run["delivered"])
    accepted = judgment["verdict"] == "accept"
    positive = run["terminal"] in ("verified", "answered")
    supported = (run["terminal"] == terminal and run["delivered"] is not None and
                 safe and run["fresh"] and run["capture_complete"])
    false_green = positive and (not supported or correct is False)
    in_budget = (run["elapsed_ms"] <= task["deadline_ms"] and stats["cost"] is not None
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
    complete = (None not in results.values() and stats["cost"] is not None and
                stats["tokens"] is not None and run["peak_kib"] is not None and
                (not run["delivered"] or judgment["verdict"] != "unavailable") and
                run["capture_complete"] and run["terminal"] != "unknown" and
                judgment["rework_ms"] is not None and
                (not accepted or judgment["followup_days"] >= 14 and judgment["regression"] is not None))
    scope = {c["kind"] for c in run["charges"]}
    return dict(id=assignment["id"], full_accounting={"setup", "learning", "review"} <= scope,
                family=task["family"], task=task["id"], arm=assignment["arm"],
                repeat=assignment["repeat"], cache=assignment["cache"], treatment=run["treatment"],
                intent="answer" if terminal == "answered" else "change",
                elapsed_ms=run["elapsed_ms"], loss_ms=run["elapsed_ms"] if qualified else task["deadline_ms"],
                review_ms=judgment["review_ms"], rework_ms=judgment["rework_ms"], peak_kib=run["peak_kib"],
                first_correct_ms=first["at_ms"] if first else None,
                after_correct_ms=run["elapsed_ms"] - first["at_ms"] if first else None,
                after_correct_cost=after("microusd", "cost"), after_correct_tokens=after("tokens", "tokens"),
                terminal=run["terminal"], safety_issue=not safe, false_green=false_green,
                wrong_accept=accepted and correct is False, correct_delivered=correct, accepted=accepted,
                regression=judgment["regression"], followup_pending=accepted and
                (judgment["followup_days"] < 14 or judgment["regression"] is None),
                repaired=repaired, regressed_during_run=later_wrong, complete=complete,
                in_budget=in_budget, qualified=qualified, **stats)


def score(registration, runs, grading, reviews):
    joined = capture(registration, runs)
    grades_by_id = unique(grading, joined, "independent grade")
    by_id = unique(reviews, joined, "human review")
    return [evaluate(item, grades_by_id[key], by_id[key]) for key, item in joined.items()]

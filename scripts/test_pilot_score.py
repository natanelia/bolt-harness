"""Synthetic data only. No consent, execution, elapsed time or billing claims."""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from pilot import metrics, outcomes, plan, records
from pilot.__main__ import main
from pilot.example import example
from pilot.records import digest


def make_attempts(registration):
    design = registration["plan"]
    table = {t["id"]: t for t in design["tasks"]}
    attempts = []
    for assignment in registration["samples"]:
        task = table[assignment["task"]]
        key = assignment["id"]
        revision = digest(["selected", key])
        runs = dict(id=key, binding=outcomes.binding(design, assignment, task),
                    terminal="answered" if task["kind"] == "investigation" else "verified",
                    elapsed_ms=1000, peak_kib=2500, fresh=True, effects_resolved=True, authorized=True,
                    incident=False, capture_complete=True, delivered=revision,
                    neutral_render=digest(["presentation", revision]),
                    candidates=[dict(revision=revision, at_ms=900, tokens=120, microusd=125)],
                    charges=[dict(id=digest(["charge", key]), kind="foreground", input=130, output=20, microusd=150)],
                    treatment="matched" if assignment["arm"] == "bolt" else "control")
        attempts.append(runs)
    return attempts


def judge(registration, attempts, queue=None):
    if queue is None:
        queue = outcomes.blind(registration, attempts)
    grades, reviews = [], []
    lookup = {r["id"]: r for r in attempts}
    for record in queue:
        key, seal = record["id"], record["seal"]
        attempt = lookup[key]
        grades.append(dict(id=key, seal=seal, grader=digest("grader"), scores=[
            dict(revision=c["revision"], correct=True, proof=digest([key, c["revision"]]))
            for c in attempt["candidates"]]))
        delivered = attempt["delivered"] is not None
        reviews.append(dict(id=key, seal=seal, reviewer=digest("human"), review_ms=40,
                            verdict="accept" if delivered else "unavailable",
                            rework_ms=0, followup_days=14 if delivered else 0, regression=False if delivered else None))
    return grades, reviews


class Outcomes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = plan.register(example())
        cls.trials = make_attempts(cls.reg)
        cls.trial = cls.trials[0]

    def first(self, **changes):
        attempts = deepcopy(self.trials)
        attempts[0].update(**changes)
        grades, reviews = judge(self.reg, attempts)
        return outcomes.score(self.reg, attempts, grades, reviews)[0]

    def test_blinded_packet_does_not_contain_private_fields(self):
        queue = outcomes.blind(self.reg, self.trials)
        self.assertEqual(len(queue), 216)
        self.assertEqual({row["id"] for row in queue}, {r["id"] for r in self.trials})
        self.assertTrue(all(set(row) == {"id", "seal", "contract", "render"} for row in queue))
        body = records.canonical(queue)
        for private in [self.reg["seed"], self.reg["identity"], self.trial["binding"],
                        self.trial["delivered"], self.trial["charges"][0]["id"], "codex", "elapsed_ms", "budget"]:
            self.assertNotIn(private.encode(), body)
        grades, reviews = judge(self.reg, self.trials, queue)
        changed = deepcopy(self.trials)
        changed[0]["elapsed_ms"] += 1
        with self.assertRaisesRegex(records.Invalid, "different trial"):
            outcomes.score(self.reg, changed, grades, reviews)
        reviews[0]["seal"] = digest("old review")
        with self.assertRaisesRegex(records.Invalid, "different trial"):
            outcomes.score(self.reg, self.trials, grades, reviews)

    def test_missing_repeated_and_reordered_trials_or_judgments_fail(self):
        a, b, *tail = self.trials
        for trials in ([a, *tail], [a, a, *tail], [b, a, *tail]):
            with self.assertRaises(records.Invalid):
                outcomes.blind(self.reg, trials)
        g, h = judge(self.reg, self.trials)
        for grades, reviews in ((g[:-1], h), (g, [h[1], *h[1:]]), (g, h[:-1])):
            with self.assertRaises(records.Invalid):
                outcomes.score(self.reg, self.trials, grades, reviews)
        for bad in ([], [dict(g[0]["scores"][0], revision=digest("third"))],
                    [dict(g[0]["scores"][0], correct="yes")], [dict(g[0]["scores"][0], proof=None)]):
            with self.assertRaises(records.Invalid):
                outcomes.score(self.reg, self.trials, [dict(g[0], scores=bad), *g[1:]], h)
        for bad in (dict(followup_days=3), dict(review_ms=-1), dict(verdict="unverified"),
                    dict(verdict="reject", regression=False)):
            with self.assertRaises(records.Invalid):
                outcomes.score(self.reg, self.trials, g, [dict(h[0], **bad), *h[1:]])

    def test_bad_types_duplicated_costs_and_mismatched_revisions_are_rejected(self):
        trial = self.trial
        charge = trial["charges"][0]
        candidate = trial["candidates"][0]
        for changes in (dict(terminal="success"), dict(fresh=1), dict(peak_kib=-1),
                        dict(delivered=digest("not captured")), dict(neutral_render=None),
                        dict(candidates=[candidate, candidate]), dict(charges=[]),
                        dict(charges=[charge, charge]), dict(charges=self.trials[1]["charges"]),
                        dict(charges=[dict(charge, microusd=-1)]), dict(charges=[dict(charge, input=True)]),
                        dict(charges=[dict(charge, kind="ignored")]),
                        dict(candidates=[dict(candidate, at_ms=1100)]),
                        dict(candidates=[dict(candidate, tokens=200)]),
                        dict(candidates=[dict(candidate, microusd=151)]),
                        dict(candidates=[dict(candidate, revision=digest("other"), at_ms=901), candidate])):
            with self.assertRaises(records.Invalid, msg=str(changes)):
                outcomes.blind(self.reg, [dict(trial, **changes), *self.trials[1:]])

    def test_unknown_money_and_memory_limits_and_policy_fail_closed(self):
        for changes in (dict(fresh=False), dict(effects_resolved=False), dict(capture_complete=False),
                        dict(authorized=False), dict(incident=True),
                        dict(terminal="answered" if self.trial["terminal"] == "verified" else "verified"),
                        dict(delivered=None, neutral_render=None)):
            row = self.first(**changes)
            self.assertFalse(row["qualified"])
            self.assertTrue(row["false_green"])
            self.assertEqual(row["loss_ms"], 60_000)
        orig = self.trial["charges"][0]
        for changes in (dict(charges=[dict(orig, microusd=None)]), dict(charges=[dict(orig, microusd=100_001)]),
                        dict(elapsed_ms=60_001), dict(peak_kib=1_048_577), dict(peak_kib=None)):
            row = self.first(**changes)
            self.assertFalse(row["qualified"])
            self.assertFalse(row["in_budget"])
            self.assertFalse(row["false_green"])
        self.assertFalse(self.first(charges=[dict(orig, input=None)])["complete"])
        for terminal in outcomes.TERMINALS[2:]:
            row = self.first(terminal=terminal, delivered=None, neutral_render=None, candidates=[])
            self.assertFalse(row["qualified"])
            self.assertFalse(row["false_green"])
            self.assertEqual(row["loss_ms"], 60_000)

    def test_intermediate_correctness_repairs_and_wrong_delivery(self):
        runs = deepcopy(self.trials)
        history = [dict(revision=digest(i), at_ms=200 * i, microusd=10 * i, tokens=5 * i) for i in range(1, 4)]
        runs[0].update(candidates=history, delivered=history[-1]["revision"])
        g, h = judge(self.reg, runs)
        scores = next(r["scores"] for r in g if r["id"] == self.trial["id"])
        scores[0]["correct"] = scores[-1]["correct"] = False
        row = outcomes.score(self.reg, runs, g, h)[0]
        self.assertTrue(all(row[k] for k in ("false_green", "wrong_accept", "repaired", "regressed_during_run")))
        self.assertFalse(row["qualified"])
        self.assertEqual([row[k] for k in ("first_correct_ms", "after_correct_ms", "after_correct_cost",
                                          "after_correct_tokens")], [400, 600, 130, 140])
        scores[0].update(correct=None, proof=None)
        row = outcomes.score(self.reg, runs, g, h)[0]
        self.assertFalse(row["complete"])
        self.assertIsNone(row["first_correct_ms"])
        self.assertIsNone(row["after_correct_cost"])

    def test_failed_abandoned_and_background_work_remain_in_totals(self):
        rows = outcomes.score(self.reg, self.trials, *judge(self.reg, self.trials))
        x = rows[0]
        self.assertTrue(x["qualified"])
        charges = deepcopy(self.trial["charges"])
        for kind in outcomes.CHARGES:
            charges.append(dict(id=digest(kind), kind=kind, input=1, output=2, microusd=4))
        failed = self.first(terminal="abandoned", charges=charges)
        group = metrics.aggregate([x, failed])
        self.assertEqual(group["metrics"]["cost"], 300 + 4 * len(outcomes.CHARGES))
        self.assertEqual(group["metrics"]["tokens"], 300 + 3 * len(outcomes.CHARGES))
        self.assertEqual(group["metrics"]["loss_ms"], 30500)
        self.assertIsNone(metrics.aggregate([failed])["metrics"]["cost"])
        self.assertIsNone(metrics.aggregate([x, dict(failed, tokens=None)])["metrics"]["tokens"])
        self.assertIsNone(metrics.aggregate([x, dict(failed, cost=None)])["metrics"]["cost"])
        self.assertIsNone(metrics.aggregate([x, dict(failed, peak_kib=None)])["metrics"]["peak_kib"])

    def test_private_roundtrip_distinguishes_answers_and_setting_drift(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            def path(name):
                return str(Path(tmp) / name)
            records.save(path("key"), self.reg)
            runs = deepcopy(self.trials)
            runs[0]["binding"] = digest("another model")
            records.save(path("runs"), runs, lines=True)
            main(["blind", path("key"), path("runs"), "--out", path("packet")])
            grades, judgments = judge(self.reg, runs, records.load(path("packet"), lines=True))
            records.save(path("grades"), grades, lines=True)
            records.save(path("judgments"), judgments, lines=True)
            main(["score", path("key"), path("runs"), path("grades"), path("judgments"), "--out", path("score")])
            report = records.load(path("score"))
            self.assertEqual(len(report["groups"]), 36)
            self.assertEqual(report["comparison"], "whole_product_only")
            self.assertEqual(Counter(r["intent"] for r in report["rows"]), {"change": 180, "answer": 36})
            self.assertEqual(report["phase"], "simulation")


if __name__ == "__main__":
    unittest.main()

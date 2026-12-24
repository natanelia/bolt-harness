"""Boundary and replay checks for planning. All inputs are synthetic."""
from collections import Counter
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from pilot import analysis as a, metrics, plan, records
from test_pilot import stage
from test_pilot_score import judge, make_attempts


def sample(registration):
    runs = make_attempts(registration)
    design = registration["plan"]
    tasks = {t["id"]: t for t in design["tasks"]}
    families = {name: index for index, name in enumerate(sorted({t["family"] for t in tasks.values()}))}
    counts = Counter()
    for assignment, run in zip(registration["samples"], runs):
        family = tasks[assignment["task"]]["family"]
        n = families[family]
        arm = assignment["arm"]
        optional = arm == "bolt"
        counts[(family, arm)] += 1
        run["elapsed_ms"] = 1000 + (n % 7) * 15 if optional else 3000 + (n % 7) * 6
        run["peak_kib"] = 2000 + n if optional else 5500
        if not optional:
            run["charges"][0].update(input=400 + n, microusd=450 + n)
            if n % 2 == 0 and counts[(family, arm)] == 1:
                run.update(terminal="timeout", candidates=[], delivered=None, neutral_render=None)
    grading, reviews = judge(registration, runs)
    by_id = {review["id"]: review for review in reviews}
    for assignment in registration["samples"]:
        family = tasks[assignment["task"]]["family"]
        by_id[assignment["id"]]["review_ms"] = 100 if assignment["arm"] != "bolt" else 25 + families[family] % 8
    return runs, grading, reviews


def confirmation():
    design = stage("confirmation")
    tasks = design["tasks"]
    design["tasks"] = [dict(task, id=f"fresh-{n}", family=f"family-{n}", lineage=f"case-{n}")
                       for n, task in enumerate(tasks * 2)]
    return design


class Analysis(TestCase):
    def test_resampling_weights_preserve_all_pairs_and_exact_percentile(self):
        reg = plan.register(stage("development"))
        rows = metrics.report(reg, *sample(reg))["rows"]
        data = a.Population(rows)
        for weights in [Counter(data.families), Counter([data.families[1]]*3 + [data.families[2]]),
                        Counter(data.families * 3)]:
            observed = data.sample(weights)
            for arm in plan.ARMS:
                expanded = [row for row in rows if row["arm"] == arm for _ in range(weights[row["family"]])]
                self.assertEqual(observed[arm], metrics.aggregate(expanded)["metrics"])

    def test_one_sided_thresholds_include_only_permitted_equalities(self):
        design = stage("simulation")
        for goal, primary in (("efficiency", "loss_ms"), ("tenfold", "tokens"), ("quality", "quality")):
            design.update(goal=goal, primary=primary)
            for metric in a.MEASURES:
                spec = a.specify(design, "codex", metric, 1.0)
                self.assertFalse(a.passes(spec, None))
                self.assertEqual(a.passes(spec, spec["threshold"]), not spec["strict"])
                if metric == "quality":
                    self.assertAlmostEqual(spec["threshold"], 0.03 if goal == "quality" else -0.02)
                    self.assertTrue(a.passes(spec, 0.031))
                    self.assertFalse(a.passes(spec, -0.021))
                elif primary == metric:
                    self.assertEqual(spec["threshold"], 0.1 if goal == "tenfold" else 0.85)
                    self.assertFalse(a.passes(spec, 0.851))
                else:
                    self.assertEqual(spec["threshold"], 1.05)
                    self.assertFalse(a.passes(spec, 1.0500001))
        spec = a.specify(design, "codex", "quality", 0.9)
        self.assertFalse(a.passes(spec, 0.93 - 0.90))
        self.assertAlmostEqual(a.ALPHA * a.DECISIONS, 0.05)

    def test_unknown_values_degenerate_runs_and_zero_baselines_can_never_prove_speedup(self):
        design = stage("simulation")
        design["absolute_limits"]["review_ms"].update(floor=5, allowance=2)
        primary = a.specify(design, "codex", "loss_ms", 0)
        self.assertIsNone(primary["threshold"])
        spec = a.specify(design, "codex", "review_ms", 1)
        self.assertEqual(spec["mode"], "absolute")
        self.assertTrue(a.passes(spec, 2))
        self.assertFalse(a.passes(spec, 3))
        for draws in ([1, 2, None], [1, 1, 1]):
            result = a.summarize(spec, 1, draws, 50)
            self.assertIsNone(result["required_families"])
            self.assertFalse(result["passed"])
        reg = plan.register(design)
        trials = make_attempts(reg)
        result = a.assess(reg, trials, *judge(reg, trials), draws=250)
        self.assertIn("uncertainty_unavailable", result["blocks"])
        self.assertIn("simulation_only", result["blocks"])
        self.assertEqual(result["result"], "experimental")

    def test_safety_missing_spend_and_settings_drift_are_independent_blocks(self):
        reg = plan.register(stage("simulation"))
        runs = make_attempts(reg)
        runs[0]["charges"][0]["microusd"] = None
        runs[1]["binding"] = records.digest("new primary")
        runs[2]["incident"] = True
        result = a.assess(reg, runs, *judge(reg, runs))
        self.assertTrue({"incomplete_observation_or_followup", "whole_product_only",
                         "safety_incident_or_false_green", "uncertainty_unavailable"} <= set(result["blocks"]))
        self.assertEqual(result["checks"], [])

    def test_tenfold_exposes_misses_and_includes_review_and_rework(self):
        design = stage("simulation")
        design["goal"] = "tenfold"
        reg = plan.register(design)
        runs, grades, reviews = sample(reg)
        one = next(t for t in runs if t["treatment"] == "matched")
        one["treatment"] = "missed"
        grades, reviews = judge(reg, runs)
        for r in reviews:
            r["rework_ms"] = 100
        result = a.assess(reg, runs, grades, reviews)
        self.assertIn("tenfold_accounting_incomplete", result["blocks"])
        self.assertAlmostEqual(result["matched_share"], 71/72)
        rows = metrics.report(reg, runs, grades, reviews)["rows"]
        pop = a.Population(rows, include_review=True)
        values = pop.sample(Counter(pop.families))
        for arm in plan.ARMS:
            filtered = [r for r in rows if r["arm"] == arm]
            self.assertEqual(values[arm]["loss_ms"], sum(r["loss_ms"] + 140 for r in filtered)/len(filtered))

    def test_forecast_is_reproducible_and_applies_only_to_fresh_confirmation(self):
        dev = plan.register(stage("development"))
        trials = sample(dev)
        forecast = a.assess(dev, *trials)
        self.assertEqual(forecast, a.assess(dev, *trials))
        self.assertEqual(forecast["blocks"], ["development_only"])
        self.assertEqual(len(forecast["checks"]), 14)
        self.assertEqual(forecast["required_families"], 30)
        self.assertEqual(forecast["result"], "experimental")
        cold = confirmation()
        for field, bad in (("primary", "review_ms"), ("change", "new-operation")):
            with self.assertRaises(records.Invalid):
                plan.register(dict(cold, **{field:bad}), [dev], forecast)
        confirm = plan.register(cold, [dev], forecast)
        data = sample(confirm)
        for previous, supplied in (([], forecast), ([dev], None), ([dev], dict(forecast, required_families=1))):
            with self.assertRaises(records.Invalid):
                a.assess(confirm, *data, previous, supplied, draws=100)
        result = a.assess(confirm, *data, [dev], forecast)
        self.assertEqual(result["effective_families"], 48)
        self.assertEqual(result["blocks"], [])
        self.assertEqual(result["result"], "eligible_for_human_review")
        self.assertTrue(all(c["passed"] for c in result["checks"]))
        # Independently test the decision rule when the study has too few
        # families, a degenerate interval or insufficient quality.
        small = plan.register(stage("confirmation"), [dev], forecast)
        small_result = a.assess(small, *sample(small), [dev], forecast, draws=100)
        self.assertIn("too_few_independent_families", small_result["blocks"])
        unplanned = plan.register(cold, [dev])
        result = a.assess(unplanned, *sample(unplanned), [dev], draws=100)
        self.assertIn("no_registered_power_estimate", result["blocks"])
        checks = deepcopy(forecast["checks"])
        checks[0].update(passed=False)
        with patch.object(a, "intervals", return_value=checks):
            result = a.assess(confirm, *data, [dev], forecast)
        self.assertIn("protected_threshold_not_met", result["blocks"])
        self.assertEqual(result["result"], "experimental")

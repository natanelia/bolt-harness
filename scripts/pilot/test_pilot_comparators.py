"""Synthetic comparator selection, blinded attribution and pre-selection replay."""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from pilot import analysis, metrics, outcomes, plan, records
from pilot.__main__ import main
from pilot.example import example
from test_pilot import stage
from test_pilot_analysis import sample
from test_pilot_score import judge, make_attempts


def study(phase, name):
    return dict(stage(phase), comparator=name, arms=example(name)["arms"])


class ComparatorTests(TestCase):
    def test_each_private_design_has_three_balanced_arms_and_fourteen_checks(self):
        for key in ("codex", "pi", "agy", "claude"):
            with self.subTest(key=key), TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                file = Path(tmp) / "example.json"
                main(["example", "--comparator", key, "--out", str(file)])
                design = records.load(file)
                self.assertEqual(design["comparator"], key)
                expected = (key, "bolt_minimal", "bolt")
                self.assertEqual(set(design["arms"]), set(expected))
                reg = plan.register(design)
                self.assertEqual(len(reg["samples"]), 216)
                for cache in plan.CACHES:
                    seq = [r["arm"] for r in reg["samples"] if r["cache"] == cache]
                    orders = Counter(tuple(seq[i:i+3]) for i in range(0, len(seq), 3))
                    self.assertEqual(orders, {order: 4 for order in permutations(expected)})
                trials = sample(reg)
                report = metrics.report(reg, *trials)
                self.assertEqual(report["comparator"], key)
                self.assertEqual({g["arm"] for g in report["groups"]}, set(expected))
                result = analysis.assess(reg, *trials, draws=50)
                self.assertEqual(result["comparator"], key)
                self.assertEqual(result["comparison"], "paired")
                self.assertEqual(result["result"], "experimental")
                self.assertEqual(result["one_sided_alpha"], 0.05 / 14)
                self.assertEqual(result["power_target"], 0.80)
                self.assertEqual([(c["control"], c["key"]) for c in result["checks"]],
                                 [(control, measure) for control in expected[:2] for measure in analysis.MEASURES])

    def test_control_key_must_match_exactly_one_external_arm(self):
        for bad in ("codex", "bolt", "PI", "antigravity", "claude-code", None, True, ["pi"]):
            with self.subTest(bad=bad), self.assertRaises(records.Invalid):
                plan.register(dict(example("pi"), comparator=bad))
        for alter in (lambda d: d.pop("comparator"),
                      lambda d: d["arms"].update(codex=example()["arms"]["codex"]),
                      lambda d: d["arms"].update(pi=d["arms"]["bolt"])):
            design = example("pi")
            alter(design)
            with self.assertRaises(records.Invalid):
                plan.register(design)

    def test_same_seed_and_build_cannot_relabel_trials_or_expose_the_arm_to_reviewers(self):
        left, right = example("agy"), example("claude")
        right["arms"]["claude"] = left["arms"]["agy"]
        with patch.object(plan.secrets, "token_hex", return_value="ab"*32):
            a, b = plan.register(left), plan.register(right)
        self.assertNotEqual(plan.protocol(left), plan.protocol(right))
        for field in ("id", "cache_scope"):
            self.assertTrue({s[field] for s in a["samples"]}.isdisjoint(s[field] for s in b["samples"]))
        attempts = make_attempts(a)
        with self.assertRaises(records.Invalid):
            outcomes.blind(b, attempts)
        with TemporaryDirectory() as tmp:
            key, runs, packet = (Path(tmp) / name for name in ("private", "runs", "review"))
            records.save(key, a)
            records.save(runs, attempts, lines=True)
            with redirect_stdout(StringIO()) as private:
                main(["check", str(key)])
            self.assertIn("Antigravity", private.getvalue())
            with redirect_stdout(StringIO()) as public:
                main(["blind", str(key), str(runs), "--out", str(packet)])
            self.assertNotIn("Antigravity", public.getvalue())
            queue = records.load(packet, lines=True)
        self.assertTrue(all(set(row) == {"id", "seal", "contract", "render"} for row in queue))
        self.assertNotIn(b"agy", records.canonical(queue))
        # Even if the assignment, build, task and scope are held fixed, a Bolt
        # observation from another comparison must fail the settings match.
        i = next(i for i, s in enumerate(a["samples"]) if s["arm"] == "bolt")
        assignment = a["samples"][i]
        task = next(t for t in left["tasks"] if t["id"] == assignment["task"])
        attempts[i]["binding"] = outcomes.binding(right, assignment, task)
        result = analysis.assess(a, attempts, *judge(a, attempts))
        self.assertEqual((result["comparator"], result["comparison"]), ("agy", "whole_product_only"))
        self.assertEqual(result["checks"], [])

    def test_confirmation_cannot_switch_or_relabel_the_pilot(self):
        dev = plan.register(study("development", "pi"))
        pending = study("confirmation", "pi")
        forecast = analysis.assess(dev, *sample(dev))
        confirm = plan.register(pending, [dev], forecast)
        self.assertEqual(analysis.previous(confirm, [dev], forecast), 30)
        for prior in (None, forecast):
            with self.assertRaises(records.Invalid):
                plan.register(study("confirmation", "agy"), [dev], prior)
        for alter in (lambda f: f.pop("comparator"), lambda f: f.update(comparator="codex"),
                      lambda f: f.update(comparison="whole_product_only"), lambda f: f.update(checks=[]),
                      lambda f: f["checks"][0].update(control="claude")):
            changed = deepcopy(forecast)
            alter(changed)
            with self.assertRaises(records.Invalid):
                plan.register(pending, [dev], changed)

    def test_legacy_codex_assignments_settings_and_forecast(self):
        # Constants from the original Codex-only implementation.
        design = example()
        design.pop("comparator")
        with patch.object(plan.secrets, "token_hex", return_value="ab"*32):
            reg = plan.register(design)
        self.assertEqual(reg["identity"], "26142aff377480a70dc21893fd13d860a41dcdb8b449c7bd5a4a885583ba48ef")
        self.assertEqual(plan.protocol(plan.check(reg)),
                         "42928532584c9a63ac184c9b48a726255d1c1db72b22f395ae5ac574fc638dd3")
        self.assertEqual([r["binding"] for r in make_attempts(reg)[:3]], [
            "6ff0a0fa9728a02e4495dc8bf6d48100a9b2838d7c85a19e8c9bce29203b0d46",
            "0292c76f5270b64c4b0730d67617c1702dfac58ecaf3f33ba056c1bba53460ca",
            "fd62131e0675a5a353f5bdc443891e8fff09f3e665ba865c1c7e111cf9b9cda5",
        ])
        legacy = stage("development")
        legacy.pop("comparator")
        dev = plan.register(legacy)
        forecast = analysis.assess(dev, *sample(dev))
        self.assertEqual(forecast.pop("comparator"), "codex")
        forecast.pop("comparison")
        confirm = plan.register(stage("confirmation"), [dev], forecast)
        self.assertEqual(analysis.previous(confirm, [dev], forecast), 30)

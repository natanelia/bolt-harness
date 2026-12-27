"""Fictional pilots only. No CLI execution, human subjects or provider traffic."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from pilot import analysis, metrics, outcomes, plan, records, series, telemetry
from pilot.__main__ import main
from pilot.example import example, simulate
from pilot.records import Invalid, digest
from test_pilot_score import judge


def protocols(*keys):
    designs = [example(k, matched=True) for k in keys]
    return [plan.register(d, also=[x for x in designs if x is not d]) for d in designs]


def phase(key, name):
    """Exercise the non-simulation validation branches with synthetic identities."""
    design = example(key, matched=True)
    design.update(experiment=f"test-{key}-{name}", phase=name)
    design["control"].update(model="test-revision", provider="test-provider",
                             route="test-route", account_class="test-account")
    for arm, identity in design["arms"].items():
        identity.update(package="test-product" if arm == key else "test-bolt",
                        publisher="test-publisher", version="test-version")
    for task in design["tasks"]:
        for field in ("id", "lineage", "family"):
            task[field] = name + "-" + task[field]
        task["consent"] = digest(["fictional", task["id"]])
    return design


class MatchedTrial(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registration, = protocols("fx")
        cls.runs, cls.grades, cls.reviews = simulate(cls.registration)

    def row(self, changes):
        # A real change to an attempt requires fresh blind grades.
        runs = [dict(self.runs[0], **changes), *self.runs[1:]]
        return outcomes.score(self.registration, runs, *judge(self.registration, runs))[0]

    def test_fx_cannot_use_a_label_only_or_unresolved_identity(self):
        design = example("codex")
        design["comparator"] = "fx"
        design["arms"]["fx"] = design["arms"].pop("codex")
        with self.assertRaisesRegex(Invalid, "release identity"):
            plan.register(design)
        for alter in (
            lambda d: d["arms"]["fx"].pop("release"),
            lambda d: d["arms"]["fx"].update(publisher="unknown"),
            lambda d: d["arms"]["fx"].update(version="latest"),
            lambda d: d["arms"]["fx"].update(package="test-bolt"),
            lambda d: d["arms"]["fx"].update(build="fx"),
            lambda d: d["control"].pop("context_tokens"),
            lambda d: d["control"].update(token_rules=None),
            lambda d: d["control"].update(route=""),
        ):
            design = phase("fx", "development")
            alter(design)
            with self.assertRaises(Invalid):
                plan.register(design)
        with self.assertRaises(Invalid):
            plan.register(dict(example("fx"), phase="development"))
        with self.assertRaisesRegex(Invalid, "Never synthesize"):
            simulate(plan.register(phase("fx", "development")))
        with self.assertRaisesRegex(Invalid, "Synthetic"):
            self.row(dict(simulation=False))

    def test_exact_controls_and_observed_binding_do_not_leak_to_blind_packet(self):
        packet = outcomes.blind(self.registration, self.runs)
        self.assertEqual(set(packet[0]), {"id", "seal", "contract", "render"})
        for text in (b"simulated", b"fixture-", b"cache_scope", b"settings", b"model"):
            self.assertNotIn(text, records.canonical(packet))
        with self.assertRaisesRegex(Invalid, "observed controls"):
            outcomes.binding(self.registration["plan"], {}, {})
        changed = deepcopy(self.runs)
        observed = changed[0]["observed"]
        observed.update(model="other", effort=None, rights=digest("more access"),
                        context_tokens=9, deadline_ms=100, token_rules=None,
                        spend_microusd=5, peak_kib=1, route="other", task=digest("stale"),
                        package="other", build=digest("another"), cache_scope="ab"*16)
        with self.assertRaisesRegex(Invalid, "different trial"):
            outcomes.score(self.registration, changed, self.grades, self.reviews)
        result = analysis.assess(self.registration, changed, *judge(self.registration, changed))
        self.assertEqual((result["comparison"], result["checks"]), ("whole_product_only", []))
        mismatched = next(g for g in result["groups"] if g["mismatches"])
        self.assertEqual(mismatched["mismatches"], {k: 1 for k in (
            "changed.model", "missing.effort", "changed.rights", "changed.context_tokens",
            "changed.deadline_ms", "missing.token_rules", "changed.spend_microusd",
            "changed.peak_kib", "changed.route", "changed.task", "changed.package",
            "changed.build", "changed.cache_scope")})
        self.assertFalse(self.row(dict(observed=None))["matched"])
        with self.assertRaises(Invalid):
            self.row(dict(observed=dict(observed, repeat=True)))
        with self.assertRaises(Invalid):
            self.row(dict(observed=dict(observed, route="https://example.invalid/?foo")))

    def test_unknown_coverage_is_not_an_eligible_hit_and_totals_include_failures(self):
        charges = deepcopy(self.runs[0]["charges"])
        base = charges[-1]
        base["call"].update(cached_input=150, eligible=True, prefix="same")
        charges.append(dict(base, id=digest("short"), kind="retry", input=10, output=50,
                            call=dict(base["call"], cached_input=0, cache_write=5,
                                      eligible=False, prefix="ineligible")))
        charges.append(dict(base, id=digest("background"), kind="background", input=300,
                            call=dict(base["call"], cached_input=None, eligible=None, prefix="changed")))
        row = self.row(dict(charges=charges, corrections=1))
        usage = telemetry.summarize([row])
        self.assertEqual(usage["attempts"], 3)
        self.assertEqual(usage["local_prefix_equality"], 1/2)
        self.assertEqual(usage["covered_input"], 210)
        self.assertEqual(usage["cached_input_share"], 150/210)
        self.assertEqual(usage["reporting_hit_rate"], 1/2)
        self.assertEqual(usage["reporting_coverage"], 2/3)
        self.assertIsNone(usage["eligible_hit_rate"])
        self.assertEqual((usage["cache_write_reports"], usage["cache_write"]), (1, 5))
        self.assertEqual((usage["reasoning"], usage["sent_bytes"]), (30, 4500))
        charges[-1]["call"].update(eligible=True)
        self.assertIsNone(telemetry.summarize([self.row(dict(charges=charges))])["eligible_hit_rate"])
        charges[-1]["call"].update(cached_input=0)
        failed = self.row(dict(charges=charges, terminal="timeout", corrections=2))
        self.assertEqual(telemetry.summarize([failed])["eligible_hit_rate"], 1/2)
        report = metrics.aggregate([row, failed])
        self.assertEqual(report["counts"]["qualified"], 1)
        self.assertEqual(report["per_qualified"], dict(cost=600, tokens=1320, input_tokens=1020,
                         output_tokens=300, elapsed_ms=2000, loss_ms=61000, review_ms=80,
                         rework_ms=0, corrections=3))

    def test_no_reuse_provider_hit_contradicts_a_matched_cache_scope(self):
        runs = deepcopy(self.runs)
        run = next(r for r in runs if r["observed"]["cache"] == "no_reuse")
        run["charges"][-1]["call"]["cached_input"] = 1
        result = analysis.assess(self.registration, runs, *judge(self.registration, runs))
        self.assertEqual(result["comparison"], "whole_product_only")
        self.assertEqual(result["checks"], [])
        self.assertTrue(any("unexpected.cache_reuse" in g["mismatches"] for g in result["groups"]))

    def test_impossible_or_double_counted_ledger_components_fail(self):
        charges = self.runs[0]["charges"]
        last = charges[-1]
        for bad in (dict(cached_input=201), dict(cached_input=110, cache_write=91),
                    dict(reasoning=51), dict(sent_bytes=-5), dict(eligible=0), dict(cache_write=True),
                    dict(prefix="assumed")):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                self.row(dict(charges=[dict(last, call=dict(last["call"], **bad))]))
        for bad in (dict(call=None), dict(basis="documented_zero"), dict(basis="unknown"),
                    dict(basis="billed", microusd=None), dict(basis="flat_subscription")):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                self.row(dict(charges=[dict(last, **bad)]))
        observed = self.row(dict(charges=[dict(last, input=None, output=None,
                                        call={k: None for k in last["call"]})]))
        stats = telemetry.summarize([observed])
        self.assertEqual(stats["attempts"], 1)
        self.assertIsNone(stats["local_prefix_equality"])
        self.assertEqual(stats["reporting_coverage"], 0)
        self.assertTrue(all(stats[k] is None for k in ("reporting_hit_rate", "eligible_hit_rate",
                                                      "cached_input_share", "cached_input", "reasoning")))

    def test_estimates_and_missing_fields_cannot_pass_promotion(self):
        runs = deepcopy(self.runs)
        runs[0]["charges"][-1]["basis"] = "estimate"
        runs[1].update(charges=None, corrections=None)
        runs[2].update(elapsed_ms=None)
        runs[3]["charges"].pop(0)
        grading, reviews = judge(self.registration, runs)
        reviews[0]["review_ms"] = None
        estimated, missing, untimed, no_setup, *_ = outcomes.score(self.registration, runs, grading, reviews)
        self.assertIsNone(estimated["cost"])
        self.assertEqual(estimated["usage"]["estimate_microusd"], 100)
        self.assertTrue(all(not r["qualified"] for r in [estimated, missing, untimed]))
        self.assertFalse(no_setup["full_accounting"])
        group = metrics.aggregate([estimated, missing, untimed])
        self.assertIsNone(group["usage"]["reporting_coverage"])
        self.assertIsNone(group["p50_ms"])
        self.assertIsNone(group["metrics"]["p95_ms"])
        result = analysis.assess(self.registration, runs, grading, reviews)
        self.assertFalse(result["checks"])
        self.assertIn("accounting_categories_missing", result["blocks"])
        self.assertIn("incomplete_observation_or_followup", result["blocks"])

    def test_known_nonexecution_is_unmeasured_and_stays_in_the_record(self):
        runs = [dict(id=r["id"], unavailable="unsupported_model") for r in self.runs]
        self.assertEqual(outcomes.blind(self.registration, runs), [])
        with TemporaryDirectory() as tmp:
            empty = Path(tmp) / "none"
            records.save(empty, [], lines=True)
            result = analysis.assess(self.registration, runs, records.load(empty, lines=True), [])
            with self.assertRaises(Invalid):
                outcomes.capture(self.registration, records.load(empty, lines=True))
        self.assertEqual(result["comparison"], "unavailable")
        self.assertEqual((result["checks"], result["matched_share"]), ([], None))
        self.assertIn("unavailable_assignments", result["blocks"])
        for group in result["groups"]:
            self.assertEqual(group["counts"]["n"], 72)
            self.assertEqual(group["counts"]["attempted"], 0)
            self.assertTrue(all(x is None for x in group["metrics"].values()))
            self.assertEqual(group["unavailable"], {"unsupported_model": 72})
        for change in (dict(terminal="failed"), dict(unavailable="decided_to_exclude"), dict(charges=[])):
            with self.assertRaises(Invalid):
                outcomes.blind(self.registration, [dict(runs[0], **change), *runs[1:]])


class ComparisonSeries(TestCase):
    def test_five_controls_and_native_model_split_share_the_error_and_power_budget(self):
        designs = [example(k, matched=True) for k in plan.EXTERNAL]
        second = deepcopy(designs[0])
        second["experiment"] = "second-model"
        second["control"]["model"] = "fixture-2"
        designs.append(second)
        regs = [plan.register(d, also=[other for other in designs if d is not other]) for d in designs]
        self.assertTrue(all(key["series"] == regs[0]["series"] for key in regs))
        report = series.audit((k, *simulate(k)) for k in regs)
        self.assertEqual((report["planned"], report["collected"], report["paired"]), (6, 6, 6))
        self.assertEqual(report["decisions"], 84)
        self.assertEqual(report["one_sided_alpha"], 0.05 / 84)
        self.assertEqual({r["comparator"] for r in report["studies"]}, set(plan.EXTERNAL))
        self.assertEqual({s["model"] for s in report["studies"] if s["comparator"] == "codex"},
                         {"fixture-1", "fixture-2"})
        single = regs[-1]
        runs = simulate(single)
        with patch.object(analysis, "intervals", return_value=[]) as bootstrap:
            result = analysis.assess(single, *runs)
        self.assertEqual(bootstrap.call_args.kwargs["decisions"], 84)
        self.assertEqual(result["draws"], 84_000)
        self.assertEqual(result["result"], "experimental")
        # A stronger correction widens a bound and increases its sample-size requirement.
        spec = analysis.specify(designs[0], "codex", "loss_ms", 1.0)
        values = [i / 100000 for i in range(70000)]
        one = analysis.summarize(spec, 0.6, values.copy(), 40)
        five = analysis.summarize(spec, 0.6, values.copy(), 40, decisions=70)
        self.assertGreater(five["bound"], one["bound"])
        self.assertGreater(five["required_families"], one["required_families"])

    def test_same_seed_different_model_has_disjoint_assignments_and_cache_partitions(self):
        left = example("pi", matched=True)
        right = deepcopy(left)
        right["control"]["model"] = "fixture-2"
        with patch.object(plan.secrets, "token_hex", return_value="ab" * 32):
            a, b = plan.register(left), plan.register(right)
        for field in ("cache_scope", "id"):
            self.assertTrue({s[field] for s in a["samples"]}.isdisjoint(s[field] for s in b["samples"]))
        self.assertNotEqual(plan.protocol(left), plan.protocol(right))
        with self.assertRaisesRegex(Invalid, "Duplicate experiment"):
            plan.register(left, also=[right])
        with self.assertRaisesRegex(Invalid, "Repeated or unordered"):
            plan.register(left, also=[dict(left, experiment="different")])
        with self.assertRaisesRegex(Invalid, "matched registrations"):
            plan.register(example(), also=[right])

    def test_missing_studies_are_kept_and_duplicate_charges_or_series_drift_rejected(self):
        a, b = protocols("claude", "agy")
        one = (a, *simulate(a))
        audit = series.audit([one])
        self.assertEqual((audit["collected"], audit["planned"]), (1, 2))
        self.assertEqual({s["comparison"] for s in audit["studies"]}, {"not_supplied", "paired"})
        self.assertEqual(audit["result"], "descriptive_only")
        with self.assertRaisesRegex(Invalid, "Duplicate study"):
            series.audit([one, one])
        solo, = protocols("agy")
        with self.assertRaisesRegex(Invalid, "differ"):
            series.audit([one, (solo, *simulate(solo))])
        other, *_ = simulate(b)
        other[0]["charges"][0]["id"] = one[1][0]["charges"][0]["id"]
        with self.assertRaisesRegex(Invalid, "Charge repeated"):
            series.audit([one, (b, other, *judge(b, other))])

    def test_confirmation_requires_every_prior_model_and_rejects_changed_plans(self):
        a, b = phase("fx", "development"), phase("pi", "development")
        first, second = plan.register(a, also=[b]), plan.register(b, also=[a])
        c, d = phase("fx", "confirmation"), phase("pi", "confirmation")
        with self.assertRaisesRegex(Invalid, "every registered development"):
            plan.register(c, [first], also=[d])
        with self.assertRaisesRegex(Invalid, "every registered development"):
            plan.register(c, [first, second])
        valid = plan.register(c, [first, second], also=[d])
        self.assertIsNone(analysis.previous(valid, [first, second], None))
        forecast = dict(schema="bolt.analysis/1", phase="development", registration=first["identity"],
                        protocol=plan.protocol(a), comparator="fx", checks=[], series=first["series"],
                        method=analysis.METHOD, decisions=28, one_sided_alpha=0.05/28, power_target=0.80,
                        draws=28_000, required_families=None)
        cold = plan.register(c, [first, second], forecast, also=[d])
        self.assertIsNone(analysis.previous(cold, [first, second], forecast))
        with self.assertRaisesRegex(Invalid, "registered series"):
            plan.register(c, [first, second], dict(forecast, series=[]), also=[d])
        for update in (dict(draws=14_000), dict(decisions=14), dict(one_sided_alpha=0.05/14)):
            altered = dict(forecast, **update)
            with self.assertRaisesRegex(Invalid, "Incompatible power"):
                plan.register(c, [first, second], altered, also=[d])

    def test_private_cli_roundtrip_is_explicitly_simulated(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()) as messages:
            def file(name):
                return str(Path(tmp) / name)
            main(["example", "--comparator", "fx", "--out", file("fx")])
            main(["example", "--matched", "--comparator", "pi", "--out", file("pi")])
            main(["register", file("pi"), "--also", file("fx"), "--out", file("key")])
            main(["check", file("key")])
            main(["simulate", file("key"), "--out", file("trials")])
            input_files = [file("key"), *(file("trials/" + f + ".jsonl") for f in ("attempts", "grades", "reviews"))]
            main(["score", *input_files, "--out", file("scores")])
            main(["series", "--study", *input_files, "--out", file("audit")])
            self.assertTrue(all(line["simulation"] for line in records.load(input_files[1], lines=True)))
            score = records.load(file("scores"))
            audit = records.load(file("audit"))
            self.assertEqual((len(score["rows"]), len(score["groups"])), (216, 36))
            self.assertEqual(audit["phase"], "simulation")
            self.assertEqual(audit["decisions"], 28)
            self.assertIn("Simulation only", messages.getvalue())
            self.assertIn("Descriptive audit only", messages.getvalue())

"""Offline controls for the alpha.8 checkout recheck. No guest or executable is started."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import check_pricing8 as check
from test_pricing_boundaries import fake_stream


def events(trial, task):
    rows = fake_stream(deepcopy(trial), task)
    plan, result = rows[0], rows[-1]["receipt"]
    plan.update(exposure="local only", inventory=result["inventory"], limits=result["limits"],
                guest_profile=result["guest_profile"], parent=None, recipe=None)
    if result["after"]["total"] == 4:
        scope = dict(kind="suite", evidence="in-process", entry=check.TEST, regressions=[])
    else:
        scope = dict(kind="function", entry=check.PRICING, function="invoice_total", purpose="repair",
                     arguments_must_survive=True, cases=[c["name"] for c in check.load(check.CONTRACT)["cases"]],
                     structure=[])
    plan["contract"]["scope"] = scope
    result["obligations"] = dict(current=0, observations=0, stale=0, required=result["after"]["check"])
    result["critical_path"] = dict(failed_operations=result["exit"], model_request_us=0,
                                   post_eligible_us=None if result["exit"] else 2, elapsed_us=12,
                                   guest_host_intervals={"samples": 2}, included_in_model={"samples": 0},
                                   guest_stages_us=9, controller_us=1, client_wait_us=0, dependent_work_us=10,
                                   outside_path_us=2)
    return rows


class Checkout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary, cls.trials, cls.delivery = check.reference(check.REPAIR)

    def test_checked_repair_and_wrong_control(self):
        suite, bad, good = self.trials.values()
        self.assertEqual(suite["candidate"], bad["candidate"])
        self.assertNotEqual(bad["candidate"], good["candidate"])
        self.assertNotEqual(suite["contract"], bad["contract"])
        self.assertEqual(bad["before"], good["before"])
        self.assertEqual([r["after"]["passed"] for r in self.trials.values()], [4, 16, 18])
        self.assertEqual(bad["after"]["failures"], list(check.WRONG))
        receipt = check.load(check.REPAIR)["check"]
        self.assertEqual(good["candidate"], receipt["candidate"])
        self.assertEqual(good["patch_digest"], receipt["patch_digest"])
        self.assertEqual(good["patch_digest"], check.json_digest("bolt.patch/1", self.delivery.decode()))

    def test_previous_release_and_changed_export_rejected(self):
        with self.assertRaises(ValueError):
            check.reference(check.ROOT / "evidence/alpha7/offline/repair.json")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "repair.json"
            report = check.load(check.REPAIR)
            path.write_text(json.dumps(dict(report, patch_sha256="0" * 64)))
            with self.assertRaises(ValueError):
                check.reference(path)

    def test_trial_rejects_disagreements(self):
        trial = self.trials["alternate-boundaries"]
        original = events(trial, "a" * 32)
        check.validate(original, trial, 1)
        for update in [
            lambda p, r: p["contract"]["scope"].update(arguments_must_survive=False),
            lambda p, r: p["contract"]["scope"]["cases"].pop(),
            lambda p, r: p.update(exposure="external"),
            lambda p, r: r["after"].update(passed=18, failures=[]),
            lambda p, r: r["after"].update(skips=1),
            lambda p, r: r["critical_path"]["guest_host_intervals"].update(samples=1),
            lambda p, r: r["critical_path"].update(outside_path_us=1),
            lambda p, r: r["usage"].update(decisions=1),
            lambda p, r: r["limits"].update(memory_mib=4096),
            lambda p, r: r.update(host_changes=True),
            lambda p, r: r.update(first_eligible_us=1),
        ]:
            rows = deepcopy(original)
            update(rows[0], rows[-1]["receipt"])
            with self.assertRaises(ValueError):
                check.validate(rows, trial, 1)

    def test_report_and_traces_are_bound(self):
        reference = self.summary, self.trials, self.delivery
        with TemporaryDirectory() as tmp, patch.object(check, "reference", return_value=reference):
            folder = Path(tmp)
            delivery = folder / "checkout.patch"
            delivery.write_bytes(self.delivery)
            runs = {}
            for i, (name, trial) in enumerate(self.trials.items()):
                task = f"{i:032x}"
                rows = events(trial, task)
                trace = folder / (name + ".jsonl")
                lines = [json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(",", ":")) for r in rows]
                trace.write_bytes(("\n".join(lines) + "\n").encode())
                runs[name] = dict(task=task, exit=rows[-1]["exit"], sha256=check.sha(trace))
            report = folder / "report.json"
            saved = dict(self.summary, runs=runs)
            report.write_text(json.dumps(saved))
            self.assertEqual(list(check.audit(folder)), list(self.trials))
            for key in ("repair_sha256", "grader", "binary", "repair", "delivery", "recheck", "contract"):
                report.write_text(json.dumps(dict(saved, **{key: "changed"})))
                with self.subTest(field=key), self.assertRaises(ValueError):
                    check.audit(folder)
            report.write_text(json.dumps(saved))
            delivery.write_bytes(check.ALTERNATE.read_bytes())
            with self.assertRaises(ValueError):
                check.audit(folder)
            delivery.write_bytes(self.delivery)
            trace.write_bytes(trace.read_bytes().splitlines(keepends=True)[0])
            runs[name]["sha256"] = check.sha(trace)
            report.write_text(json.dumps(saved))
            with self.assertRaises(ValueError):
                check.audit(folder)


if __name__ == "__main__":
    unittest.main()

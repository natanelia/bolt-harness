"""Negative controls for the checkout audit. No executable, guest or account is used."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import check_pricing_boundaries as check


def fake_stream(trial, task):
    """Create only the fields the saved-report audit consumes, in a temporary directory."""
    failed = bool(trial["after"]["failures"])
    status = "failed" if failed else "verified"
    problems = [dict(status="failed", reason="The current candidate contradicts a required check.")] if failed else []
    result = dict(trial, task=task, status=status, exit=int(failed), reasons=problems,
                  first_eligible_us=None if failed else 10, elapsed_us=12)
    plan = dict(event="plan", intent="check", account="none", billing="none", host_apply=False, model=None,
                selection=trial["scope"], checker=trial["checker"], base=trial["base"],
                contract=dict(id=trial["contract"]))
    records = [plan]
    for op, data in [("baseline", dict(revision=trial["base"])), ("evidence", trial["before"]),
                     ("change", dict(base="r1", revision=trial["candidate"], patch_bytes=trial["patch_bytes"])),
                     ("candidate", dict(revision=trial["candidate"])), ("evidence", trial["after"])]:
        records.append(dict(event="progress", operation=op, data=data))
    records.append(dict(event="terminal", receipt=result, status=status, exit=int(failed)))
    return [dict(row, schema="bolt.event/1", task=task, seq=i+1) for i, row in enumerate(records)]


class Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary, cls.trials = check.reference()

    def test_exact_patch_and_counterexamples(self):
        suite, alternate, checkout = self.trials.values()
        self.assertEqual(suite["candidate"], alternate["candidate"])
        self.assertNotEqual(suite["candidate"], checkout["candidate"])
        self.assertEqual(alternate["before"], checkout["before"])
        self.assertEqual([r["after"]["passed"] for r in self.trials.values()], [4, 16, 18])
        self.assertEqual(alternate["after"]["failures"], list(check.WRONG))
        # Compute the totals directly from the independent billing rules.
        negative = {}
        for case in check.load(check.CONTRACT)["cases"]:
            lines, voucher = case["args"]
            value = sum(line["quantity"] * line["unit_cents"] for line in lines)
            fee = 550 if 0 < value < 5000 else 0
            self.assertEqual(case["before"], max(0, value + fee - voucher))
            self.assertEqual(case["after"], value - min(value, voucher) + fee)
            if not fee and voucher > value:
                negative[case["name"]] = value - voucher
        self.assertEqual(negative, check.WRONG)

    def test_forged_rejection_or_missing_evidence(self):
        trial = self.trials["alternate-boundaries"]
        good = fake_stream(trial, "c" * 32)
        check.validate(good, trial, 1)
        for field, value in (("status", "verified"), ("first_eligible_us", 1), ("host_changes", True),
                             ("usage", dict(trial["usage"], decisions=1)), ("candidate", "0" * 64),
                             ("after", dict(trial["after"], observed_digest="a" * 64)),
                             ("after", dict(trial["after"], skips=1)), ("unresolved_effects", ["MCP"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                rows = deepcopy(good)
                rows[-1]["receipt"][field] = value
                check.validate(rows, trial, 1)
        with self.assertRaises(ValueError):
            check.validate(good[:2] + good[3:], trial, 1)
        with self.assertRaises(ValueError):
            check.validate(good, trial, 0)

    def test_saved_report_rejects_rewritten_traces_and_inputs(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            runs = {}
            for index, (name, trial) in enumerate(self.trials.items()):
                task = f"{index:032x}"
                rows = fake_stream(trial, task)
                trace = folder / (name + ".jsonl")
                trace.write_bytes(b"".join(json.dumps(r, ensure_ascii=False, separators=(",", ":"),
                                                          sort_keys=True).encode() + b"\n" for r in rows))
                runs[name] = dict(task=task, exit=rows[-1]["exit"], sha256=check.sha(trace))
            report = dict(self.summary, runs=runs)
            file = folder / "report.json"
            file.write_text(json.dumps(report))
            self.assertEqual(list(check.audit(folder)), list(self.trials))
            for field in ("binary", "repair", "contract", "alternate", "delivery", "checkout_unchanged"):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    file.write_text(json.dumps(dict(report, **{field: None})))
                    check.audit(folder)
            trace.write_bytes(trace.read_bytes().splitlines(keepends=True)[0])
            runs[name]["sha256"] = check.sha(trace)
            file.write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                check.audit(folder)


if __name__ == "__main__":
    unittest.main()

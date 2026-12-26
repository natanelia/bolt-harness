"""Exercise the checkout repair oracle without starting a peer or guest."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_addon_repair as demo
from check_evidence import EVIDENCE


class CheckoutRepair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = demo.inputs()
        cls.expected = demo.oracle(cls.files)
        cls.delivery = EVIDENCE / "release/python-patch"
        cls.receipt = json.loads((cls.delivery / "receipt.json").read_bytes())

    def test_independent_oracle_matches_preexisting_release(self):
        for key in ("base", "candidate", "scope"):
            self.assertEqual(self.expected[key], self.receipt[key])
        self.assertEqual(self.expected["manifest"], json.loads((self.delivery / "base.json").read_bytes()))
        self.assertEqual(self.expected["patch"], (self.delivery / "change.patch").read_bytes())
        for phase, revision in (("before", "base"), ("after", "candidate")):
            grade = demo.expected_grade(phase == "before", self.expected[revision], self.receipt["contract"])
            self.assertEqual(grade, self.receipt[phase])

    def test_ambiguous_and_stale_inputs(self):
        with self.assertRaises(ValueError):
            demo.oracle({**self.files, demo.PRICING: self.files[demo.PRICING] * 2})
        for path in (demo.TEST, demo.SHIPPING):
            changed = demo.oracle({**self.files, path: self.files[path] + b"\n"})
            self.assertEqual(changed["patch"], self.expected["patch"])
            self.assertNotEqual(changed["base"], self.expected["base"])
            self.assertNotEqual(changed["candidate"], self.expected["candidate"])

    def test_only_edit_a_returned_span_after_the_protected_failure_and_policy(self):
        addons = demo.addons
        checks = dict(required=dict(entry=demo.TEST), baseline=self.receipt["before"], candidate=None)
        rule = dict(name="review-pricing", body=addons.SKILL.read_text().split("\n---\n", 1)[1])
        mcp = dict(alias="handbook", available=False)
        catalog = dict(extension=dict(tools=[dict(name="source.definition")]), code=dict(op="run"), mcp=mcp)
        value = dict(rule=addons.RULE)
        for name, (line, body) in addons.SPANS.items():
            value[name] = dict(path=demo.PRICING, start=line, end=line, text=body.decode(), base="r0",
                               editable=True, span="s37" if name == "formula" else "s21")
        result = dict(advisory=True, tool="code", calls=5, value=value)
        context = dict(mode="fix", goal=demo.GOAL, files=self.expected["scope"], base="r0", remaining_edits=1,
                       remaining_decisions=1, checks=checks, skills=dict(documents=[rule]), addons=catalog,
                       recent=[dict(op="run", result=result)])

        def decide():
            return demo.decide(dict(prompt=json.dumps(context)), 1, self.expected)

        self.assertEqual(decide(), demo.change("r0", "s37", demo.OLD, demo.NEW))
        for obj, key, wrong in ((checks, "baseline", self.receipt["after"]), (value, "rule", "Unknown"),
                                (mcp, "available", True), (value["formula"], "base", "r1"),
                                (value["formula"], "editable", False), (result, "advisory", False)):
            original = obj[key]
            obj[key] = wrong
            with self.subTest(key=key), self.assertRaises(ValueError):
                decide()
            obj[key] = original


class RepairReport(unittest.TestCase):
    capture = EVIDENCE / "alpha7/offline/repair.json"
    executable = "d12e78683e241dd3fddfec77b4e6a18f39e59f68c93c24e01d0997180823bcbf"

    def test_public_receipts_and_matching_events(self):
        report = demo.audit_report(self.capture, self.executable)
        expected = demo.oracle(demo.inputs())
        for intent in ("fix", "check"):
            receipt = report[intent]
            plan = dict(event="plan", task=receipt["task"], intent=intent, base=receipt["base"],
                        checker=receipt["checker"], selection=receipt["scope"], contract={"id": receipt["contract"]})
            if intent == "fix":
                plan["addons"] = receipt["addons"]
                plan["local"] = {k: v for k, v in receipt["local"].items() if k != "fixture"}
            events = [plan, *[dict(operation="evidence", data=receipt[p]) for p in ("before", "after")],
                      dict(receipt=receipt)]
            policy = receipt["limits"]["policy_id"]
            self.assertEqual(demo.audit(events, intent, expected, policy), receipt)
            events.pop(1)
            with self.assertRaises(ValueError):
                demo.audit(events, intent, expected, policy)

    def test_mutated_public_receipts(self):
        raw = self.capture.read_bytes()
        task = json.loads(raw)["fix"]["task"]
        changes = [
            ("binary", "a" * 64), ("inference", 0), ("checkout_unchanged", False), ("reviewed", False),
            ("patch_sha256", "f" * 64), ("fix.usage.local_requests", 3), ("fix.usage.mcp_requests", True),
            ("fix.addons.skills.0.id", "e" * 64), ("fix.addons.mcp.principal", "unknown"),
            ("fix.addons.extensions.0.name", "other"), ("fix.local.fixture", False),
            ("fix.obligations.stale", 0), ("fix.before.example.diagnostic", "1 != 550"),
            ("fix.before.observed_digest", "0" * 64), ("fix.after.skips", 1), ("fix.limits.max_changes", 2),
            ("check.task", task), ("check.after.example.inventory", "0" * 64), ("check.contract", "a" * 64),
            ("check.after.revision", "b" * 64), ("check.checker", "1" * 64), ("check.usage.local_requests", 1),
            ("check.critical_path.guest_host_intervals.samples", 1), ("check.host_changes", True),
            ("check.scope.2.editable", True), ("check.unresolved_effects", ["pending"]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "repair.json"
            self.enterContext(patch.object(demo, "LAB", path.parent.resolve()))
            path.write_bytes(raw)
            demo.audit_report(path, self.executable)
            for name, value in changes:
                obj = json.loads(raw)
                target = obj
                *prefix, key = name.split(".")
                for field in prefix:
                    target = target[int(field) if field.isdigit() else field]
                target[key] = value
                path.write_text(json.dumps(obj))
                with self.subTest(name=name), self.assertRaises(ValueError):
                    demo.audit_report(path, self.executable)

    def test_external_report_is_checked_against_current_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "repair.json"
            path.write_bytes(self.capture.read_bytes())
            current = demo.platforms.source_inputs()
            with patch.object(demo.platforms, "current_inputs", return_value=current):
                demo.audit_report(path, self.executable)
                current["src/main.rs"] += b"\n"
                with self.assertRaisesRegex(ValueError, "Checker differs from source"):
                    demo.audit_report(path, self.executable)

    def test_independent_binary_identity_and_unambiguous_framing(self):
        with self.assertRaises(ValueError):
            demo.audit_report(self.capture, "1" * 64)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            for data in (b'{"fix": {}, "fix": {}}', b" " * 65536 + b"{}", self.capture.read_bytes()[:-12]):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    demo.audit_report(path, self.executable)


if __name__ == "__main__":
    unittest.main()

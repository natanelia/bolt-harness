#!/usr/bin/env python3
"""Audit the paired BedrockBudget evidence without invoking a checker or AWS."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_bedrock_budget as protocol


def report():
    return json.loads(protocol.REPORT.read_bytes(), object_pairs_hook=protocol.unique)


class TestBedrockBudget(unittest.TestCase):
    def test_negative_coverage_and_mapping(self):
        _, config, cases = protocol.inputs()
        rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
        self.assertEqual(len(rules), 30)
        self.assertIn("PROPERTY Terminates", config)
        self.assertEqual(set(rules), {rule for group, _, _, rule, _ in cases if group == "mutations"})
        readme = (protocol.HERE / "README.md").read_text(encoding="utf-8")
        table = readme.split("## Bedrock reservations and cache reporting", 1)[1].split("The arithmetic cut", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_evidence_inventory(self):
        summary = protocol.audit(report())
        self.assertEqual((summary["mutations"], summary["witnesses"]), (80, 39))
        self.assertEqual(set(summary["engines"]), {"tla-ts", "tlc"})
        self.assertEqual({item[0] for item in protocol.inputs()[2]}, {"mutations", "witnesses"})

    def test_matching_errors_in_both_engines(self):
        for change in (
            lambda row: row.update(states=float(row["states"])),
            lambda row: row.update(generated=0),
            lambda row: row["mutations"].pop("mixed_classes"),
            lambda row: row["mutations"]["charge_twice"].update(steps=True),
            lambda row: row["mutations"]["partial_effective"].update(violated="Share"),
            lambda row: row["witnesses"].pop("HistoricalV1"),
            lambda row: row["witnesses"].pop("FutureNew"),
            lambda row: row["witnesses"]["EqualCostSwap"].update(steps=4),
            lambda row: row["witnesses"]["ObservedSubset"].update(steps=1),
        ):
            data = report()
            for row in data["engines"].values():
                change(row)
            with self.assertRaises(ValueError):
                protocol.audit(data)

    def test_incomplete_provenance(self):
        for change in (
            lambda data: data["engines"].pop("tlc"),
            lambda data: data["engines"]["tla-ts"].update(version="other"),
            lambda data: data["files"].pop("check_bedrock_budget.py"),
            lambda data: data["files"].pop("package-lock.json"),
            lambda data: data["files"].update({"BedrockBudget.tla": "0" * 64}),
        ):
            data = report()
            change(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"steps":1,"steps":2}', object_pairs_hook=protocol.unique)


if __name__ == "__main__":
    unittest.main()

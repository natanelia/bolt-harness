#!/usr/bin/env python3
"""Audit the paired Learning evidence without invoking a checker or model."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_learning as protocol


def report():
    return json.loads(protocol.REPORT.read_bytes(), object_pairs_hook=protocol.unique)


class TestLearning(unittest.TestCase):
    def test_negative_coverage_and_mapping(self):
        _, config, cases = protocol.inputs()
        rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
        self.assertEqual(len(rules), 31)
        self.assertIn("PROPERTY Terminates", config)
        self.assertEqual(set(rules), {rule for group, _, _, rule, _ in cases if group == "mutations"})
        readme = (protocol.HERE / "Learning.md").read_text(encoding="utf-8")
        table = readme.split("## Runtime map", 1)[1].split("## Finite experiments", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_evidence_inventory(self):
        summary = protocol.audit(report())
        self.assertEqual((summary["mutations"], summary["witnesses"]), (183, 42))
        self.assertEqual(set(summary["engines"]), {"tla-ts", "tlc"})
        self.assertEqual({item[0] for item in protocol.inputs()[2]}, {"mutations", "witnesses"})

    def test_required_paths(self):
        for row in report()["engines"].values():
            probes = row["witnesses"]
            self.assertEqual([probes[name]["steps"] for name in (
                "Renewal", "NoRead", "NoDispatch", "LostResponse", "Prepared", "Withheld", "LateStop"
            )], list(range(2, 9)))
            for label in ("CitedRanges", "SearchedAgain", "FreshDisagreement"):
                self.assertEqual(probes[label]["steps"], 8)
            self.assertEqual(probes["ChallengeLimit"]["steps"], row["depth"])
            # A missing report must be detected in observation and after enrollment.
            self.assertEqual(row["mutations"]["train_unknownCache"]["steps"], 2)
            self.assertEqual(row["mutations"]["ignore_unknownCache"]["steps"], 3)

    def test_matching_errors_in_both_engines(self):
        for change in (
            lambda row: row.update(states=float(row["states"])),
            lambda row: row.update(generated=0),
            lambda row: row["mutations"].pop("prefix_crosses_accounts"),
            lambda row: row["mutations"]["buy_extra_turn"].update(steps=True),
            lambda row: row["mutations"]["partial_coverage"].update(violated="Usage"),
            lambda row: row["witnesses"].pop("SearchedAgain"),
            lambda row: row["witnesses"].pop("NewAccount"),
            lambda row: row["witnesses"]["Withheld"].update(steps=4),
            lambda row: row["witnesses"]["ChallengeLimit"].update(steps=1),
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
            lambda data: data["files"].pop("check_learning.py"),
            lambda data: data["files"].pop("package-lock.json"),
            lambda data: data["files"].update({"Learning.tla": "0" * 64}),
        ):
            data = report()
            change(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"steps":1,"steps":2}', object_pairs_hook=protocol.unique)


if __name__ == "__main__":
    unittest.main()

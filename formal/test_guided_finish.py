#!/usr/bin/env python3
"""Offline integrity and coverage checks for the guided completion experiment."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_guided_finish as protocol


def report():
    return protocol.read(protocol.REPORT)


class TestGuidedFinish(unittest.TestCase):
    def test_controls_and_implementation_map(self):
        _, config, cases = protocol.inputs()
        rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
        self.assertEqual(len(rules), 24)
        self.assertIn("PROPERTY Terminates", config)
        self.assertEqual(set(rules), {rule for group, _, _, rule, _ in cases if group == "mutations"})
        notes = (protocol.HERE / "GuidedFinish.md").read_text(encoding="utf-8")
        table = notes.split("## Implementation map", 1)[1].split("## Bounds", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_complete_pair(self):
        data = report()
        summary = protocol.audit(data)
        self.assertEqual((summary["mutations"], summary["witnesses"]), (111, 27))
        self.assertEqual(set(summary["engines"]), {"tla-ts", "tlc"})
        for row in data["engines"].values():
            examples = row["witnesses"]
            for name in ("Saved", "Later", "Unverified", "Checked", "CheckedLost", "CheckedLate",
                         "Fallback", "LostAck", "Late"):
                self.assertEqual(examples[name]["steps"], row["depth"], name)
            self.assertEqual(examples["StaleOffer"]["steps"], 3)
            self.assertEqual(examples["PostSeal"]["steps"], 7)
            self.assertEqual(row["mutations"]["skip_overlaps"]["violated"], "Unique")
            self.assertEqual(row["mutations"]["prose_verifies"]["violated"], "NoPromotion")

    def test_agreement_alone_cannot_pass(self):
        for change in (
            lambda row: row.update(states=float(row["states"])),
            lambda row: row.update(depth=9),
            lambda row: row["mutations"].pop("allow_null"),
            lambda row: row["mutations"]["same_rights"].update(steps=True),
            lambda row: row["mutations"]["first_match"].update(violated="Fresh"),
            lambda row: row["witnesses"].pop("Generic"),
            lambda row: row["witnesses"]["Fallback"].update(steps=4),
        ):
            data = report()
            for row in data["engines"].values():
                change(row)
            with self.assertRaises(ValueError):
                protocol.audit(data)

    def test_source_coverage(self):
        for change in (
            lambda data: data["engines"].pop("tla-ts"),
            lambda data: data["engines"]["tlc"].update(version="other"),
            lambda data: data["files"].pop("check_guided_finish.py"),
            lambda data: data["files"].pop("check.py"),
            lambda data: data["files"].pop("package-lock.json"),
            lambda data: data["files"].update({"GuidedFinish.cfg": "0" * 64}),
        ):
            data = report()
            change(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)

    def test_file_boundaries(self):
        with tempfile.TemporaryDirectory() as root:
            candidate = Path(root) / "evidence"
            candidate.write_bytes(b" " * 262143 + b"{}")
            with self.assertRaisesRegex(ValueError, "Oversized"):
                protocol.read(candidate)
            candidate.write_text('{"a":{"steps":3,"steps":4}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                protocol.read(candidate)
            candidate.write_bytes(b'{"engines":')
            with self.assertRaises(json.JSONDecodeError):
                protocol.read(candidate)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Audit the paired ChatMemory evidence without invoking a checker or provider."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_memory as protocol


def report():
    return json.loads(protocol.REPORT.read_bytes(), object_pairs_hook=protocol.unique)


class TestChatMemory(unittest.TestCase):
    def test_negative_coverage_and_mapping(self):
        _, config, cases = protocol.inputs()
        rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
        self.assertEqual(len(rules), 22)
        self.assertIn("PROPERTY Terminates", config)
        self.assertEqual(set(rules), {rule for group, _, _, rule, _ in cases if group == "mutations"})
        readme = (protocol.HERE / "ChatMemory.md").read_text(encoding="utf-8")
        table = readme.split("## Implementation map", 1)[1].split("## Bounds", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_evidence_inventory(self):
        summary = protocol.audit(report())
        self.assertEqual((summary["mutations"], summary["witnesses"]), (66, 28))
        self.assertEqual(set(summary["engines"]), {"tla-ts", "tlc"})
        self.assertEqual({item[0] for item in protocol.inputs()[2]}, {"mutations", "witnesses"})

    def test_regression_inventory(self):
        for row in report()["engines"].values():
            examples = row["witnesses"]
            self.assertEqual(examples["AppendRow"]["steps"], row["depth"])
            self.assertEqual(examples["Trim"]["steps"], 4)
            for name in ("Downgraded", "PeerRegrant", "PeerFirst", "Forgot", "Rename", "PartialSave"):
                self.assertEqual(examples[name]["steps"], 2)
            for name in ("Guessed", "ReadAgain", "NoWrite", "GrantChanged"):
                self.assertEqual(examples[name]["steps"], 3)
            self.assertEqual(row["mutations"]["trust_path_alone"]["violated"], "OnlyCurrent")
            self.assertEqual(row["mutations"]["drop_on_read_only"]["violated"], "Preserved")

    def test_matching_errors_in_both_engines(self):
        for change in (
            lambda row: row.update(states=float(row["states"])),
            lambda row: row.update(generated=0),
            lambda row: row["mutations"].pop("allow_chmod"),
            lambda row: row["mutations"]["peer_then_local"].update(steps=True),
            lambda row: row["mutations"]["reuse_s1"].update(violated="OnlyCurrent"),
            lambda row: row["witnesses"].pop("WholeView"),
            lambda row: row["witnesses"].pop("NoPrefix"),
            lambda row: row["witnesses"]["Trim"].update(steps=3),
            lambda row: row["witnesses"]["AppendRow"].update(steps=1),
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
            lambda data: data["files"].pop("check_memory.py"),
            lambda data: data["files"].pop("package-lock.json"),
            lambda data: data["files"].update({"ChatMemory.tla": "0" * 64}),
        ):
            data = report()
            change(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"steps":1,"steps":2}', object_pairs_hook=protocol.unique)


if __name__ == "__main__":
    unittest.main()

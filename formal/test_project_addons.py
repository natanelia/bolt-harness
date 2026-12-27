#!/usr/bin/env python3
"""Audit ProjectAddons without starting the model checkers."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_project_addons as protocol


def report():
    return json.loads(protocol.REPORT.read_bytes(), object_pairs_hook=protocol.unique)


class TestProjectAddons(unittest.TestCase):
    def test_each_rule_has_one_runtime_mapping(self):
        readme = (protocol.HERE / "README.md").read_text(encoding="utf-8")
        table = readme.split("## Project chat with selected add-ons", 1)[1].split("The modeled plan", 1)[0]
        rules = protocol.CONFIG.read_text().split("INVARIANTS")[1].split("PROPERTY")[0].split()
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_source_and_complete_inventory(self):
        _, config, variants = protocol.inputs()
        self.assertEqual(len(variants), 89)
        self.assertEqual(len(protocol.MUTANTS), 63)
        self.assertEqual(len(protocol.PROBES), 26)
        self.assertEqual(len(config.split("INVARIANTS")[1].split("PROPERTY")[0].split()), 22)
        self.assertIn("PROPERTY Terminates", config)
        summary = protocol.audit(report())
        self.assertEqual(summary["mutations"], len(protocol.MUTANTS))
        self.assertEqual(summary["witnesses"], len(protocol.PROBES))
        self.assertEqual(set(summary["engines"]), {"tla-ts", "tlc"})

    def test_identical_but_wrong_reports_fail(self):
        for corruption in (
            lambda row: row.update(generated=0),
            lambda row: row.update(states=float(row["states"])),
            lambda row: row["mutations"].pop("drop_extensions"),
            lambda row: row["witnesses"].pop("WrongRight"),
            lambda row: row["mutations"].pop("reuse_reverse"),
            lambda row: row["mutations"]["install_after_pack"].update(steps=True),
            lambda row: row["mutations"]["live_selection"].update(violated="Human"),
            lambda row: row["witnesses"].pop("ExactReselection"),
            lambda row: row["witnesses"]["LiveStale"].update(steps=1),
        ):
            data = report()
            for engine in data["engines"].values():
                corruption(engine)
            with self.assertRaises(ValueError):
                protocol.audit(data)

    def test_stale_or_incomplete_provenance_fails(self):
        for corruption in (
            lambda data: data["engines"].pop("tlc"),
            lambda data: data["engines"]["tla-ts"].update(version="changed"),
            lambda data: data["files"].pop("check_project_addons.py"),
            lambda data: data["files"].pop("package-lock.json"),
            lambda data: data["files"].update({"ProjectAddons.tla": "0" * 64}),
        ):
            data = report()
            corruption(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"states":1,"states":2}', object_pairs_hook=protocol.unique)


if __name__ == "__main__":
    unittest.main()

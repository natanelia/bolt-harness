#!/usr/bin/env python3
"""Offline provenance, negative coverage and runtime mapping for TrustedSave."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_trusted_save as protocol


def report():
    return json.loads(protocol.REPORT.read_bytes(), object_pairs_hook=protocol.unique)


class TestTrustedSave(unittest.TestCase):
    def test_every_rule_has_a_negative_control_and_runtime_mapping(self):
        _, config, cases = protocol.inputs()
        rules = config.split("INVARIANTS")[1].split("PROPERTY")[0].split()
        self.assertEqual(len(rules), 34)
        self.assertIn("PROPERTY Terminates", config)
        controlled = {rule for group, _, _, rule, _ in cases if group == "mutations"}
        self.assertEqual(controlled, set(rules))

        readme = (protocol.HERE / "README.md").read_text(encoding="utf-8")
        table = readme.split("## Saving and reviewing a Trusted edit", 1)[1].split("The model assumes", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_inventory_and_receipts(self):
        summary = protocol.audit(report())
        self.assertEqual((summary["mutations"], summary["witnesses"]), (99, 60))
        self.assertEqual(set(summary["engines"]), {"tla-ts", "tlc"})
        self.assertEqual({item[0] for item in protocol.inputs()[2]}, {"mutations", "witnesses"})

    def test_two_wrong_reports_are_not_consensus(self):
        for change in (
            lambda row: row.update(states=float(row["states"])),
            lambda row: row.update(depth=1),
            lambda row: row["mutations"].pop("second_renew"),
            lambda row: row["mutations"].pop("unverified_fileB"),
            lambda row: row["mutations"].pop("intent_badIndex"),
            lambda row: row["mutations"].pop("retain_unsynced"),
            lambda row: row["mutations"]["unpin_v2"].update(steps=True),
            lambda row: row["mutations"]["premature_ack"].update(violated="Held"),
            lambda row: row["witnesses"].pop("SavedUnchecked"),
            lambda row: row["witnesses"]["Second_revoke"].update(steps=1),
            lambda row: row["witnesses"].pop("ChangedMarker_verify"),
            lambda row: row["witnesses"].pop("ChangedOriginals_verify"),
            lambda row: row["witnesses"].pop("OrphanedBackup"),
            lambda row: row["witnesses"].pop("TornSettlement"),
            lambda row: row["witnesses"]["Saved_cancelled"].update(steps=3),
        ):
            data = report()
            for row in data["engines"].values():
                change(row)
            with self.assertRaises(ValueError):
                protocol.audit(data)

    def test_engine_and_source_identity(self):
        for change in (
            lambda data: data["engines"].pop("tlc"),
            lambda data: data["engines"]["tla-ts"].update(version="other"),
            lambda data: data["files"].pop("check_trusted_save.py"),
            lambda data: data["files"].pop("package-lock.json"),
            lambda data: data["files"].update({"TrustedSave.tla": "0" * 64}),
        ):
            data = report()
            change(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"steps":1,"steps":2}', object_pairs_hook=protocol.unique)


if __name__ == "__main__":
    unittest.main()

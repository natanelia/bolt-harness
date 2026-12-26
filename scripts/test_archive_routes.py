"""Archived alpha.8 reports retain their checker when read from a later release."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_lanes
import audit_platforms8 as archive
import check_addon_repair as repair


class ArchiveRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = archive.LAB / "offline/repair.json"
        cls.lanes = archive.LAB / "lanes"
        cls.binary = repair.load(cls.report)["binary"]

    def test_pinned_reports_remain_readable_with_a_newer_checker(self):
        with tempfile.TemporaryDirectory() as empty, patch.object(archive, "ROOT", Path(empty)), \
                patch.object(archive, "version_at", return_value="5.0.0-alpha.9"), \
                patch.object(archive,
                             "current_inputs", side_effect=AssertionError("Unexpected live controller")), \
                patch.object(audit_lanes.platforms, "current_inputs",
                             side_effect=AssertionError("Unexpected live checkout")):
            checked = repair.audit_report(self.report, self.binary)["check"]
            _, checker, _ = audit_lanes.context(self.lanes, None)
            self.assertEqual(checked["checker"], checker)
            with self.assertRaisesRegex(ValueError, "alpha.8 Linux executable"):
                archive.receipt_inputs("0" * 64)

    def test_unlisted_copy_binds_to_current_controller(self):
        source = archive.receipt_inputs(self.binary)
        source["src/main.rs"] += b"\n"
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(audit_lanes.platforms, "current_inputs", return_value=source):
            root = Path(directory)
            target = root / "offline/repair.json"
            target.parent.mkdir()
            target.write_bytes(self.report.read_bytes())
            with self.assertRaisesRegex(ValueError, "Checker differs"):
                repair.audit_report(target, self.binary)
            for name in ("lanes/report.json", "platforms/builds.jsonl"):
                (root / name).parent.mkdir()
                (root / name).write_bytes((archive.LAB / name).read_bytes())
            with self.assertRaises(ValueError):
                audit_lanes.context(root / "lanes", None)


if __name__ == "__main__":
    unittest.main()

"""Offline companion verification must neither execute the app nor conflate records with bytes."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_companion11 as companion
from release_bundle import sha


class Companion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = companion.downloads.gate.records()

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Ran a process")))
        self.enterContext(patch.object(companion.downloads.gate, "records", return_value=self.release))
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_reports_only_reopen_the_same_app(self):
        report = companion.audit()
        self.assertFalse(report["archive_checked"] or report["programs_executed"] or report["publisher_authenticated"])
        self.assertEqual(report["reports"], ["audit", "fixture", "idle", "infer"])
        self.assertEqual(report["record"]["files"], 289)
        self.assertEqual(report["record"]["terminal"], self.release.linux["sha256"])

    def test_every_report_must_match(self):
        for name in companion.REPORTS:
            file = name + ".json"
            (self.directory/file).write_bytes((companion.NOTES/file).read_bytes())
        for file in self.directory.iterdir():
            raw = file.read_bytes()
            file.write_bytes(raw + b"\n")
            with self.subTest(name=file.name), self.assertRaisesRegex(ValueError, "Changed local"):
                companion.audit(folder=self.directory)
            file.write_bytes(raw)

    def test_other_app_still_rejected_with_locally_consistent_reports(self):
        with patch.object(companion.downloads, "receipts", return_value=({}, {}, {"sha256": "a"*64})):
            with self.assertRaisesRegex(ValueError, "releases disagree"):
                companion.audit()

    def test_original_filename_exact_length_exact_bytes_and_no_links(self):
        data = b"not a program"
        record = dict(file="test.tar.gz", bytes=len(data), sha256=sha(data))
        path = self.directory/record["file"]
        other = self.directory/"other.tar.gz"
        path.write_bytes(data)
        companion.check_bytes(path, record)
        other.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "name"):
            companion.check_bytes(other, record)
        for changed in (b"X" + data[1:], data + b"X", data[:-1]):
            path.write_bytes(changed)
            with self.assertRaises(ValueError):
                companion.check_bytes(path, record)
        path.unlink()
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, "regular file"):
            companion.check_bytes(path, record)


if __name__ == "__main__":
    unittest.main()

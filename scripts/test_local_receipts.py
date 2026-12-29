"""Use the prior real companion as a fixed compatibility and negative control."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_downloads11 as previous
import local_receipts as local
from release_bundle import encode

NAME = "Bolt-Local-0.3.0-linux-x86_64.tar.gz"
PIN = "f85108062a495b255eebf84ee763946e7c28935a905b54756666ac016eeca652"


class Companion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = local.load(previous.NOTES / "local")
        _, checks, cls.install = previous.receipts(previous.NOTES, previous.gate.records())
        cls.launch = checks["local"]

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Ran the package")))

    def test_compatible_receipt_and_explicit_archive_status(self):
        review = replace(previous.review, companion=(NAME, PIN))
        result = review.audit()
        self.assertEqual(result["companion"]["reports_checked"], 4)
        self.assertFalse(result["companion"]["archive_checked"])
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / NAME
            archive.write_bytes(b"bad companion")
            with self.assertRaisesRegex(ValueError, "archive name or length"):
                review.audit(local=archive)
            with self.assertRaisesRegex(ValueError, "No reviewed companion"):
                previous.review.audit(local=archive)

    def test_identity_and_raw_receipts_are_bound(self):
        for name in local.NAMES:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "evidence differs"):
                records = dict(self.records)
                records[name] += b" "
                local.verify(records, PIN, NAME, self.install, self.launch)
        for change in (dict(self.launch, launcher="0"*64), dict(self.launch, model="0"*64)):
            with self.assertRaises(ValueError):
                local.verify(self.records, PIN, NAME, self.install, change)
        with self.assertRaises(ValueError):
            local.verify(self.records, PIN, NAME, dict(self.install, files=self.install["files"] + 1), self.launch)

    def test_repinning_incomplete_checks_is_insufficient(self):
        for name, keys, value in (
            ("infer", ("restart", "runs", 1, "cancel", "percent"), 0),
            ("infer", ("restart", "runs", 1, "fresh_rchar"), 1),
            ("infer", ("welcome", "interpreter_stopped"), 1),
            ("infer", ("welcome", "expected_value"), False),
            ("idle", ("welcome", "inactive_until_request"), False),
            ("idle", ("restart", "pins", "peer.py"), "different"),
            ("idle", ("first_request",), True),
            ("fixture", ("restart", "runs", 0, "crash"), False),
            ("fixture", ("restart", "runs", 1, "cited"), False),
            ("fixture", ("unchanged",), False),
            ("fixture", ("sha256",), "0"*64),
        ):
            record = json.loads(self.records[name])
            current = record
            for key in keys[:-1]:
                current = current[key]
            current[keys[-1]] = value
            changed = dict(self.records, **{name: encode(record)})
            with self.subTest(name=name, keys=keys), self.assertRaises(ValueError):
                local.verify(changed, local.fingerprint(changed), NAME, self.install, self.launch)


if __name__ == "__main__":
    unittest.main()

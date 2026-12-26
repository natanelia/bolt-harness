"""Offline alpha.8 release checks using archived runs as temporary test data."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_sessions8 as a


class SessionReports(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.window = root / "window.json"
        self.session = root / "session.json"
        self.binary = root / "fixture"
        self.binary.write_bytes(b"test executable")
        self.sha = a.resume.sha(self.binary)
        source = patch.object(a.platforms, "audit", return_value=({}, {"linux-x86_64": {"sha256": self.sha}}))
        source.start()
        self.addCleanup(source.stop)
        original = a.resume.ARCHIVE
        self.page = a.window.read_report(original / "session-window/pilot.json")
        self.recovery = a.resume.load(original / "history-session-a7.json")
        # Keep these modified samples inside this test's temporary directory.
        self.page["tools"]["candidate"]["sha256"] = self.sha
        self.recovery["binary"] = self.sha
        self.store(self.window, self.page)
        self.store(self.session, self.recovery)

    def store(self, path, record):
        if path == self.window:
            record = dict(record, sha256=a.window.digest(record))
        path.write_bytes(a.window.encode(record))

    def audit(self):
        return a.audit(self.window, self.session, self.binary)

    def rejects(self, path, *changes):
        original = self.page if path == self.window else self.recovery
        for change in changes:
            with self.subTest(case=change.__code__.co_firstlineno):
                record = deepcopy(original)
                change(record)
                self.store(path, record)
                with self.assertRaises(ValueError):
                    self.audit()
        self.store(path, original)

    def test_combined_result_and_identity(self):
        report = self.audit()
        self.assertEqual(report["binary"], self.sha)
        self.assertEqual(report["control"], a.window.ALPHA7)
        self.assertEqual(report["window"], self.page["summary"])
        self.assertEqual(report["session"]["prompt_ns"], self.recovery["summary"]["prompt_ns"])
        self.assertEqual(report["session"]["replay_ns"], self.recovery["audit_summary"]["wall_ns"])
        self.binary.write_bytes(b"old executable")
        with self.assertRaises(ValueError):
            self.audit()

    def test_both_reports_use_registered_release_and_host(self):
        self.rejects(self.window,
                     lambda r: r["tools"]["candidate"].update(sha256="e" * 64),
                     lambda r: r["tools"]["control"].update(sha256="e" * 64),
                     lambda r: r["drivers"].pop("compare.py"),
                     lambda r: r["host"].update(model="Another machine"),
                     lambda r: r["after"].pop("pressure"))
        self.rejects(self.session,
                     lambda r: r.update(binary=a.window.ALPHA7),
                     lambda r: r.update(script="e" * 64),
                     lambda r: r.update(launcher="e" * 64),
                     lambda r: r["host"].update(quota="max 100000"),
                     lambda r: r["before"].update(memory_limit="0"))
        with patch.object(a, "DRIVERS", "a" * 64), self.assertRaises(ValueError):
            self.audit()

    def test_pages_after_resealing(self):
        self.rejects(self.window,
                     lambda r: r["controls"]["other_root"].update(grants_restored=1),
                     lambda r: r["final"].update(bytes=r["initial"]["bytes"] + 1),
                     lambda r: r["samples"].pop(),
                     lambda r: r["samples"][0]["order"].reverse(),
                     lambda r: r["samples"][0]["arms"]["native"].update(launches=True),
                     lambda r: r["warmup"]["arms"]["legacy"].update(stale_reviews=9),
                     lambda r: r["samples"][0]["arms"]["tasks"].update(cpu_us=1),
                     lambda r: r["summary"]["native"]["wall_ns"].update(p95=0))

    def test_recovery_measurements_and_controls(self):
        self.rejects(self.session,
                     lambda r: r["rejected"].pop(),
                     lambda r: r["append_command_ns"].pop(),
                     lambda r: r.update(turns=5000.0),
                     lambda r: r["samples"].pop(),
                     lambda r: r["samples"][0].update(maxrss_kib=True),
                     lambda r: r["audit"].pop(),
                     lambda r: r["audit_summary"]["wall_ns"].update(p50=1),
                     lambda r: r["summary"]["forced_switches"].update(p50=False),
                     lambda r: r["audit_after"].update(time_ns=1),
                     lambda r: r.update(unknown=True))

    def test_missing_duplicate_and_changed_records(self):
        for path in (self.window, self.session):
            saved = path.read_bytes()
            for invalid in (b"", b'{"samples":[],' + saved[1:], b"{}", saved[:-7]):
                path.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    self.audit()
            path.unlink()
            with self.assertRaises(ValueError):
                self.audit()
            path.write_bytes(saved)
        self.window.write_bytes(a.window.encode(dict(self.page, sha256="c" * 64)))
        with self.assertRaises(ValueError):
            self.audit()


if __name__ == "__main__":
    unittest.main()

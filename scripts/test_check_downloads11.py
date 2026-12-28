"""Replay the installed app, access transitions and the exact packaged evidence selection."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_downloads11 as download
from download_replay import apps
from release_bundle import LINUX, Distribution, encode, sha


class ReviewedRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = download.gate.records()

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Ran a process")))
        self.enterContext(patch.object(download.gate, "records", return_value=self.release))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for name in ("SHA256SUMS", "app-install.json", "readback.json", "gate-replay.json"):
            (self.folder/name).write_bytes((download.NOTES/name).read_bytes())

    def test_receipts_are_consistent_and_never_mean_downloads_have_been_opened(self):
        data = download.audit(folder=self.folder)
        self.assertEqual(data["installed_files"], 286)
        self.assertFalse(data["extra_install_report_matched"])
        for name in ("app_archives_checked", "developer_archives_checked"):
            self.assertEqual(data[name], 0)
        self.assertFalse(data["ir_archive_checked"] or data["programs_executed"])
        pins, checked, app = download.receipts(self.folder, self.release)
        self.assertEqual(pins[apps.archive_name(LINUX, self.release.version)], app["sha256"])
        self.assertEqual(checked["apps"], pins)
        self.assertEqual(set(checked), {"inputs", *download.gate.OPTIONAL})
        self.assertEqual(checked["runtime"]["script_outputs"], 9)
        self.assertTrue(checked["prefix"]["bundled"] and checked["witness"]["bundled"])
        self.assertIs(app["sandbox"]["model_connected"], False)
        self.assertEqual(app["sandbox"]["lines"], [7, 9])
        self.assertTrue(app["sandbox"]["denied"] and app["sandbox"]["restart"])

    def test_installation_including_downgrade_and_restart_must_replay(self):
        path = self.folder/"rerun.json"
        data = json.loads((self.folder/"app-install.json").read_bytes())
        path.write_bytes(encode(data))
        self.assertTrue(download.audit(installed=path)["extra_install_report_matched"])
        for key, value in (("lines", [1, 9]), ("denied", ""), ("restart", ""), ("model_connected", 0)):
            path.write_bytes(encode(dict(data, sandbox={**data["sandbox"], key: value})))
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "clean installation"):
                download.audit(installed=path)

    def test_changed_proof_cannot_reauthorize_itself(self):
        for original in self.folder.iterdir():
            raw = original.read_bytes()
            if original.name == "gate-replay.json":
                data = json.loads(raw)
                data.pop("evidence_sha256")
                data["checked"].pop("prefix")
                data["not_checked"] = ["prefix"]
                original.write_bytes(encode(dict(data, evidence_sha256=sha(encode(data)))))
            else:
                original.write_bytes(raw+b"\n")
            with self.subTest(name=original.name), self.assertRaises(ValueError):
                download.audit(folder=self.folder)
            original.write_bytes(raw)

    def test_archive_and_driver_inventories_are_bound_to_the_app(self):
        pins, report, install = download.receipts(self.folder, self.release)
        bundle = Distribution({}, {}, {}, {})
        with patch.object(download.gate, "distribution", return_value=bundle), patch.object(
                apps, "check", return_value=pins) as compare, patch.object(
                apps, "select", return_value=[None]*(install["files"]-1)):
            with self.assertRaisesRegex(ValueError, "developer archive"):
                download.audit(self.folder)
            compare.assert_not_called()
            bundle.archives = report["dist"]["archives"]
            with self.assertRaisesRegex(ValueError, "Different install driver"):
                download.audit(self.folder)


if __name__ == "__main__":
    unittest.main()

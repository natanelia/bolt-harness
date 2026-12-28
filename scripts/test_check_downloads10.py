"""Download receipts can be replayed from source without starting the agent or any package."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import check_downloads10 as replay
from check_downloads10 import gate
import check_release11


class Downloads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = gate.records(gate.LAB, gate.LAB / "inputs.json.gz")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        shutil.copytree(replay.NOTES, self.data)
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Ran a program during replay")))
        self.enterContext(patch.object(gate, "records", return_value=self.release))

    def test_new_format_requires_complete_inventory_and_matching_apps(self):
        gate11 = check_release11
        verifier = replay.Review(gate11, "", "", "")
        apps = {"test.tar.gz": "approved"}
        checked = dict.fromkeys(gate11.OPTIONAL)
        checked.update(inputs=gate11.INPUTS, dist={"metadata": "meta"}, apps=apps)
        data = dict(schema="bolt.release-check/2", not_checked=[], checked=checked)
        self.assertEqual(verifier.metadata(data, apps), "meta")
        for altered in (dict(data, not_checked=["stress"]), dict(data, schema="bolt.release-check/1"),
                        dict(data, checked=dict(checked, inputs="changed")),
                        dict(data, checked=dict(checked, extra=True)), dict(data, checked=dict(checked, apps={})),
                        dict(data, checked={k: v for k, v in checked.items() if k != "stress"})):
            with self.assertRaises(ValueError):
                verifier.metadata(altered, apps)

    def test_archives_omitted_are_never_reported_checked(self):
        result = replay.audit(folder=self.data)
        self.assertEqual(result["app_archives_checked"], 0)
        self.assertEqual(result["developer_archives_checked"], 0)
        self.assertFalse(result["ir_archive_checked"] or result["programs_executed"])
        self.assertEqual(result["installed_files"], 276)
        for kwarg in ("portable", "llvm"):
            with self.subTest(kwarg=kwarg), self.assertRaisesRegex(ValueError, "Supply --dist"):
                replay.audit(**{kwarg: self.data})

    def test_supplied_report_must_retain_exact_types_and_effects(self):
        path = self.data / "app-install.json"
        data = json.loads(path.read_bytes())
        extra = self.data / "rerun.json"
        extra.write_text(json.dumps(data))
        self.assertTrue(replay.audit(installed=extra)["extra_install_report_matched"])
        for k, v in (("sandbox", {**data["sandbox"], "model_connected": 0}),
                     ("launch", {**data["launch"], "restored": False}),
                     ("archive", "other.tar.gz"), ("sha256", "0" * 64)):
            extra.write_text(json.dumps({**data, k: v}))
            with self.subTest(field=k), self.assertRaisesRegex(ValueError, "clean installation"):
                replay.audit(installed=extra)
        extra.write_bytes(b'{"schema":"other",' + path.read_bytes()[1:])
        with self.assertRaises(ValueError):
            replay.audit(installed=extra)

    def test_pin_covers_release_and_independent_records(self):
        for name in ("app-install.json", "readback.json", "SHA256SUMS", "gate-replay.json"):
            path = self.data / name
            raw = path.read_bytes()
            if name == "gate-replay.json":
                doc = json.loads(raw)
                doc.pop("evidence_sha256")
                doc["production_ready"] = True
                path.write_bytes(gate.encode(dict(doc, evidence_sha256=gate.sha(gate.encode(doc)))))
            else:
                path.write_bytes(raw + b"\n")
            with self.subTest(name=name), self.assertRaises(ValueError):
                replay.audit(folder=self.data)
            path.write_bytes(raw)

    def test_each_archive_must_match_reviewed_release(self):
        pins, checked, report = replay.receipts(self.data, self.release)
        bundle = gate.Distribution({}, {}, {}, {})
        with patch.object(gate, "distribution", return_value=bundle), \
                patch.object(replay.apps, "check", return_value={}) as apps:
            with self.assertRaisesRegex(ValueError, "developer archive hashes"):
                replay.audit(self.data)
            apps.assert_not_called()
            bundle.archives = checked["dist"]["archives"]
            with self.assertRaisesRegex(ValueError, "portable archive hashes"):
                replay.audit(self.data)
            apps.return_value = pins
            with patch.object(replay.apps, "select", return_value=["incomplete"]):
                with self.assertRaisesRegex(ValueError, "file count"):
                    replay.audit(self.data)
            self.assertEqual(report["sha256"], pins[report["archive"]])


if __name__ == "__main__":
    unittest.main()

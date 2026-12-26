"""Offline controls for the alpha.9 lane evidence carried into a later distribution."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_lanes as audit
import check_alpha9 as archive


class LaneArchive9(unittest.TestCase):
    root = archive.LAB / "lanes"

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected executable")))

    def test_replay_on_a_newer_controller(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(archive.platforms, "ROOT", Path(folder)), \
                patch.object(archive.platforms, "version_at", return_value="5.0.0-alpha.10"), \
                patch.object(archive.platforms, "current_inputs", side_effect=AssertionError("Live source")), \
                patch.object(audit.platforms, "current_inputs", side_effect=AssertionError("Live checker")):
            results = audit.audit(self.root)
            self.assertEqual(results["correct"]["rejected_check_us"], 0)
            self.assertGreater(results["scripted"]["rejected_check_us"], 0)

    def test_wrong_binary_or_fixture(self):
        with self.assertRaisesRegex(ValueError, "alpha.9 Linux executable"):
            archive.receipt_inputs("0" * 64)
        binary = archive.audit()["targets"][archive.NATIVE]["sha256"]
        sources = archive.receipt_inputs(binary)
        with patch.object(archive, "receipt_inputs", return_value=sources):
            for name in ("graph.py", "acceptance.json", "correct.patch", "clear.patch", "mutate.patch"):
                key = "tests/fixtures/lanes/" + name
                with self.subTest(name=name), patch.dict(sources, {key: sources[key] + b"\n"}), \
                        self.assertRaisesRegex(ValueError, "alpha.9 lane fixture"):
                    audit.context(self.root, None)

    def test_external_copy_has_no_archive_privileges(self):
        binary = archive.audit()["targets"][archive.NATIVE]["sha256"]
        sources = archive.receipt_inputs(binary)
        sources["src/main.rs"] += b"\n"
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(archive, "receipt_inputs", side_effect=AssertionError("Used old checkout")), \
                patch.object(audit, "ROOT", Path(directory)), \
                patch.object(audit.platforms, "current_inputs", return_value=sources):
            root = Path(directory)
            for name in ("lanes/report.json", "platforms/builds.jsonl"):
                (root / name).parent.mkdir()
                (root / name).write_bytes((archive.LAB / name).read_bytes())
            with self.assertRaisesRegex(ValueError, "Changed verifier"):
                audit.context(root / "lanes", None)

    def test_reader_accepts_only_bounded_regular_records(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                audit.read(root)
            path = root / "report.json"
            for data in (b"", b"{}", b" " * (128 * 1024) + b"\n"):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    audit.read(path)

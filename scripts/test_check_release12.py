"""Input, version, inventory and isolation checks for the alpha.12 reader."""
import re
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_release11 as previous
import check_release12 as gate
import package
import preview_gate


class Release12(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("reader started a child")))

    def test_checker_is_derived_from_the_reviewed_input_archive(self):
        source = gate.input_files()
        self.assertEqual(package.package_version(source), gate.VERSION)
        image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
        self.assertEqual(len(source), 178)
        self.assertEqual(package.check_fingerprint(source, image.decode(), True)[1],
                         "04e166a53086c063e0d1cfac1970809de739d717b3ca67ebf1b8bf098245da31")
        with patch.object(gate.core.platform, "version_at", return_value="5.0.0-alpha.13"), \
             patch.object(gate.core, "current_inputs", side_effect=AssertionError("used different inputs")):
            self.assertEqual(source, gate.input_files())
        with patch.object(gate, "read", return_value=b"damaged"):
            with self.assertRaisesRegex(ValueError, "input archive"):
                gate.input_files()

    def test_old_build_never_identifies_the_new_release(self):
        self.assertNotEqual(previous.INPUTS, gate.INPUTS)
        self.assertNotEqual(previous.EXECUTABLE, gate.EXECUTABLE)
        old = previous.records()
        with patch.object(gate.core, "build_records", return_value=old):
            with self.assertRaisesRegex(ValueError, "Wrong alpha.12"):
                gate.records()
        with self.assertRaises(ValueError):
            gate.records(previous.LAB)

    def test_unknown_profiles_and_incomplete_selections(self):
        with self.assertRaisesRegex(ValueError, "Unknown preview"):
            preview_gate.audit(SimpleNamespace(VERSION="presented by a recording"), Path("."))
        for request in (dict(llvm=Path("zip")), dict(readback=Path("report")),
                        dict(apps=Path("app")), dict(required=["wrong"])):
            with self.assertRaises(ValueError):
                gate.audit(**request)

    def test_only_requested_checks_appear_in_the_digest(self):
        class Pinned:
            def summary(self):
                return {"test": "inventory"}
        with patch.object(gate, "records", return_value=Pinned()):
            with self.assertRaisesRegex(ValueError, "Missing requested checks"):
                gate.audit(required=["runtime"])
            result = gate.audit()
        self.assertFalse(result["production_ready"] or result["publisher_authenticated"])
        self.assertEqual(result["checked"], {"inputs": gate.INPUTS})
        self.assertEqual(result["not_checked"], sorted(gate.OPTIONAL))
        self.assertEqual(result.pop("evidence_sha256"), gate.sha(gate.encode(result)))


if __name__ == "__main__":
    unittest.main()

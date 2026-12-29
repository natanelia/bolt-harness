"""Keep the login shortcut release and older measurements separate."""
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import check_release13 as prior
import check_release14 as gate
import package


class Release14(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))

    def test_pinned_source_and_checker(self):
        source = gate.input_files()
        self.assertEqual(package.package_version(source), gate.VERSION)
        image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
        self.assertEqual(package.check_fingerprint(source, image.decode(), True)[1],
                         "e6206b70a9cd5e0ea309b24d2ce4a8aee117ed44a5bf451113d423c848d917d9")
        with patch.object(gate.core.platform, "version_at", return_value="5.0.0-alpha.15"), \
             patch.object(gate.core, "current_inputs", side_effect=AssertionError("mixed versions")):
            self.assertEqual(source, gate.input_files())
        with patch.object(gate, "read", return_value=b"damaged"):
            with self.assertRaisesRegex(ValueError, "input archive"):
                gate.input_files()

    def test_no_reuse_of_prior_binary_or_measurements(self):
        self.assertNotEqual(prior.EXECUTABLE, gate.EXECUTABLE)
        with patch.object(gate.core, "build_records", return_value=prior.records()):
            with self.assertRaisesRegex(ValueError, "Wrong alpha.14"):
                gate.records()
        for option in ("interactive", "checkout", "cli", "files", "runtime", "stress", "local"):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "historical"):
                gate.audit(**{option: Path("archived")})

    def test_checks_must_be_requested_and_complete(self):
        with patch.object(gate, "records") as records:
            records.return_value.summary.return_value = {}
            with self.assertRaisesRegex(ValueError, "Missing requested checks"):
                gate.audit(required=["apps"])
            result = gate.audit()
        self.assertEqual(result["checked"], {"inputs": gate.INPUTS})
        self.assertFalse(result["production_ready"] or result["publisher_authenticated"])


if __name__ == "__main__":
    unittest.main()

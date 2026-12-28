"""A delivered patch, guest probe and selected tools must all use this release."""
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from audit_witness import witness_check
import check_release11 as gate


class Witness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = gate.records()

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Ran an app during audit")))
        self.sample = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("offline", "lanes", "platforms"):
            shutil.copytree(gate.LAB / folder, self.sample / folder)

    def test_recheck_frozen_inputs_in_newer_checkout(self):
        proof = witness_check(self.build, self.sample, None)
        self.assertEqual(proof["trials"], 5)
        self.assertEqual(proof["passed"], 6)
        self.assertGreater(proof["timing"]["scripted"]["rejected_check_us"], 0)
        with patch.object(gate.core.platform, "version_at", return_value="5.0.0-alpha.12"), \
             patch.object(gate.core, "current_inputs", side_effect=AssertionError("Used later build")):
            self.assertEqual(proof, witness_check(self.build, self.sample, None))

    def test_packaged_proof_needs_selected_peer(self):
        common = {self.build.series + p.relative_to(self.sample).as_posix(): gate.sha(p.read_bytes())
                  for p in self.sample.rglob("*") if p.is_file()}
        drivers = json.loads((self.sample / "offline/agent-addons.json").read_bytes())["inputs"]
        report = SimpleNamespace(common={**common, **drivers})
        self.assertTrue(witness_check(self.build, self.sample, report)["bundled"])
        report.common["integrations/local/peer.py"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Packaged add-on drivers"):
            witness_check(self.build, self.sample, report)

    def test_cannot_mix_captures_or_omit_a_required_outcome(self):
        for file in ("offline/doctor-guest.json", "offline/agent-addons.json", "lanes/correct.jsonl"):
            path = self.sample / file
            saved = path.read_bytes()
            path.write_bytes((gate.LAB.parent / "alpha10" / file).read_bytes())
            with self.subTest(old=file), self.assertRaises(ValueError):
                witness_check(self.build, self.sample, None)
            path.write_bytes(saved)
        path = self.sample / "lanes/mutate.jsonl"
        path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))
        with self.assertRaises(ValueError):
            witness_check(self.build, self.sample, None)


if __name__ == "__main__":
    unittest.main()

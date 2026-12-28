"""Replay all delivery paths without access to a runner or a model."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_release10 as gate


class WitnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = gate.records(gate.LAB)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for folder in ("offline", "platforms", "lanes"):
            shutil.copytree(gate.LAB / folder, self.root / folder)
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Replay started a process")))

    def test_equal_outcome_across_all_three_paths(self):
        proof = gate.observation(self.build, "witness", self.root, None)
        self.assertEqual(proof["trials"], 5)
        self.assertEqual(proof["passed"], 6)
        self.assertTrue(proof["scripted"])
        self.assertGreater(proof["timing"]["scripted"]["rejected_check_us"], 0)
        self.assertEqual(proof["timing"]["correct"]["rejected_check_us"], 0)
        self.assertEqual(proof["checker"], self.build.checker)
        self.assertFalse(proof["bundled"])

    def test_inconsistent_probe(self):
        target = self.root / "offline/doctor-guest.json"
        original = target.read_bytes()
        for key, value in (("status", "partial"), ("checker", "c" * 64), ("replayed", 1),
                           ("elapsed_us", True), ("first_eligible_us", None), ("host_changes", True),
                           ("before", None), ("after", None), ("sha256", "d" * 64)):
            record = json.loads(original)
            record[key] = value
            target.write_text(json.dumps(record))
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.witness_check(self.build, self.root, None)

    def test_disabled_server_must_be_untouched(self):
        path = self.root / "offline/agent-addons.json"
        addon = json.loads(path.read_bytes())
        addon["cases"]["no_grants"]["mcp_requests"] = 1
        path.write_text(json.dumps(addon))
        with self.assertRaisesRegex(ValueError, "add-on authority"):
            gate.witness_check(self.build, self.root, None)

    def test_unrelated_capture_or_incomplete_bundle(self):
        with self.assertRaises(ValueError):
            gate.witness_check(replace(self.build, checker="0" * 64), self.root, None)
        with self.assertRaisesRegex(ValueError, "Packaged lane"):
            gate.witness_check(self.build, self.root, SimpleNamespace(common={gate.SERIES + "lanes/report.json": "0" * 64}))
        path = self.root / "lanes/scripted.trace.jsonl"
        path.write_bytes(path.read_bytes()[:-50])
        with self.assertRaises(ValueError):
            gate.witness_check(self.build, self.root, None)

    def test_missing_or_linked(self):
        path = self.root / "lanes/clear.jsonl"
        path.unlink()
        with self.assertRaises((ValueError, OSError)):
            gate.witness_check(self.build, self.root, None)
        path.symlink_to(gate.LAB / "lanes/clear.jsonl")
        with self.assertRaises(ValueError):
            gate.witness_check(self.build, self.root, None)

"""Offline checks of the recorded pair and protected counterexample."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_addon_repair as repair
import check_pricing9 as historical
import check_pricing10 as study
import check_release10 as gate


class Pricing10(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = gate.records(gate.LAB)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.path = self.folder / study.REPAIR
        self.path.parent.mkdir()
        shutil.copyfile(gate.LAB / study.REPAIR, self.path)
        shutil.copytree(gate.LAB / study.FOLDER, self.folder / study.FOLDER)
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Replay started a process")))

    def test_full_grade_and_provenance(self):
        version = historical.release.VERSION
        result = gate.checkout_check(self.build, self.folder, None)
        self.assertEqual(historical.release.VERSION, version)
        self.assertNotEqual(version, gate.VERSION)
        self.assertTrue(result["scripted"])
        self.assertFalse(result["bundled"])
        self.assertNotEqual(result["repair"], result["recheck"])
        self.assertEqual(result["original_alternate"], ("verified", 4, 4))
        self.assertEqual(result["expanded_alternate"], ("failed", 16, 18))
        self.assertEqual(result["expanded_repair"], ("verified", 18, 18))
        self.assertEqual(result["binary"], self.build.linux["sha256"])

    def test_runner_and_aggregate_bytes(self):
        pair = json.loads(self.path.read_bytes())
        expected = repair.wire_usage(pair["exchanges"])
        for key in ("cache", "transport"):
            self.assertEqual(pair["fix"]["usage"][key], expected[key])
        self.assertEqual(expected["transport"]["request_bodies"], 2)
        self.assertIsNone(expected["cache"]["observed_hit_rate"])
        self.assertNotIn("cache", pair["check"]["usage"])
        for wire in (None, [], [pair["exchanges"][0]], [True] * 2,
                     [dict(prompt=True, request=2, response=1)] * 2,
                     [dict(prompt=5, request=5, response=1)] * 2,
                     [dict(prompt=5, request=10, response=80_000)] * 2):
            with self.assertRaises(ValueError):
                repair.wire_usage(wire)

    def test_new_local_counters_cannot_be_dropped_or_fabricated(self):
        original = self.path.read_bytes()
        for field, value in (("schema", "bolt.addon-repair/1"), ("exchanges", []),
                             ("fix.usage.cache.observed_hit_rate", 1),
                             ("fix.usage.transport.request_bodies", True),
                             ("fix.usage.transport.projection_bytes", 1),
                             ("check.usage.transport", {})):
            target = pair = json.loads(original)
            keys = field.split(".")
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = value
            self.path.write_text(json.dumps(pair))
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.replay(self.folder, self.build)
        for counter in ("prompt", "request", "response"):
            pair = json.loads(original)
            pair["exchanges"][1][counter] += 1
            self.path.write_text(json.dumps(pair))
            with self.subTest(counter=counter), self.assertRaises(ValueError):
                repair.audit_report(self.path, self.build.linux["sha256"])

    def test_stale_or_partly_packaged(self):
        with self.assertRaises(ValueError):
            gate.checkout_check(replace(self.build, checker="0" * 64), self.folder, None)
        package = SimpleNamespace(common={gate.SERIES + study.REPAIR: gate.sha(self.path.read_bytes())})
        with self.assertRaisesRegex(ValueError, "Packaged repair"):
            gate.checkout_check(self.build, self.folder, package)
        trace = self.folder / study.FOLDER / "alternate-boundaries.jsonl"
        trace.write_bytes(trace.read_bytes()[:-100])
        with self.assertRaises(ValueError):
            gate.checkout_check(self.build, self.folder, None)

    def test_linked_evidence(self):
        self.path.unlink()
        self.path.symlink_to(gate.LAB / study.REPAIR)
        with self.assertRaises(ValueError):
            gate.checkout_check(self.build, self.folder, None)

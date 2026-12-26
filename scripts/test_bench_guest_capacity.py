"""Recheck the incomplete shared-guest pilot and reject misleading success summaries."""
import json
from pathlib import Path
import unittest

from bench_guest_capacity import audit, audit_run
from compare import ROOT, terminal

HERE = ROOT / "evidence" / "development" / "guest-capacity"


def receipt(name):
    return terminal((HERE / name).read_bytes())[-1]["receipt"]


class Capacity(unittest.TestCase):
    def setUp(self):
        self.header, self.serial = map(json.loads, (HERE / "initial-python.jsonl").read_text().splitlines())
        self.task = self.serial["tasks"][1]

    def test_complete_serial_measurement_is_not_a_pair(self):
        self.assertEqual(audit_run(self.serial), 24832326930)
        with self.assertRaises(ValueError):
            audit(HERE / "initial-python.jsonl")

    def test_lost_acknowledgement_never_became_verification(self):
        lost = receipt("initial-unresolved.jsonl")
        complete = receipt("initial-complete.jsonl")
        self.assertEqual(lost["status"], "unresolved")
        self.assertEqual(lost["exit"], 6)
        self.assertIsNone(lost["before"])
        self.assertIsNone(lost["after"])
        self.assertEqual(lost["usage"]["guest_attempts"], 1)
        self.assertEqual(lost["memory"]["pool"]["committed_before_mib"], 640)
        self.assertEqual(complete["status"], "verified")
        self.assertEqual(complete["memory"]["pool"]["participants_before"], 0)
        effect, = lost["unresolved_effects"]
        _, action, full_id, name, image, observed = (HERE / "initial-removal.txt").read_text().split()
        self.assertEqual((action, name, image, observed), ("destroy", "bh-"+effect, lost["runner"], effect))
        self.assertRegex(full_id, r"^[0-9a-f]{64}$")
        self.assertEqual(lost["runner"], complete["runner"])

    def test_missing_second_task_cannot_imply_a_speedup(self):
        one = receipt("diagnostic-only.jsonl")
        self.assertEqual(one["status"], "verified")
        self.assertEqual(one["memory"]["pool"]["participants_before"], 0)
        with self.assertRaises(ValueError):
            audit(HERE / "diagnostic-only-build.jsonl")

    def test_different_checks(self):
        self.task["receipt"]["after"]["observed_digest"] = "a"*64
        with self.assertRaises(ValueError):
            audit_run(self.serial)

    def test_missing_attachment(self):
        self.task["spans"][0]["metrics"]["guest"]["attach_us"] = 0
        with self.assertRaises(ValueError):
            audit_run(self.serial)

    def test_repeated_dispatch(self):
        original, second = self.task["spans"]
        second["metrics"]["effect_id"] = original["metrics"]["effect_id"]
        with self.assertRaises(ValueError):
            audit_run(self.serial)

    def test_unavailable_result(self):
        del self.task["receipt"]
        self.task["unavailable"] = "exhausted"
        with self.assertRaises(ValueError):
            audit_run(self.serial)

    def test_wrong_memory_accounting(self):
        self.task["receipt"]["memory"]["pool"]["committed_before_mib"] = 0
        self.task["receipt"]["memory"]["pool"]["participants_before"] = 1
        with self.assertRaises(ValueError):
            audit_run(self.serial)

    def test_misleading_overlap(self):
        self.serial["parallel"] = True
        with self.assertRaises(ValueError):
            audit_run(self.serial)


if __name__ == "__main__":
    unittest.main()

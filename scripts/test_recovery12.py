"""Replay large session records independently of both previous clocks."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import bench_recovery10 as base
import bench_recovery11 as old
import bench_recovery12 as current
import check_release10
import check_release12 as pins


class Recovery12(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.log = pins.LAB / "interactive/recovery.json"
        cls.data = current.read_report(cls.log)

    def test_isolated_protocols(self):
        plans = [lab.protocol(False) for lab in (base, old, current)]
        self.assertEqual([p["schema"] for p in plans], ["bolt.recovery/10", "bolt.recovery/11", "bolt.recovery/12"])
        self.assertEqual(len({p["build"]["sha256"] for p in plans}), 3)
        self.assertEqual(plans[-1], self.data["protocol"])
        with self.assertRaises(ValueError):
            old.audit(self.data)
        with self.assertRaises(ValueError):
            current.audit(dict(self.data, protocol=current.protocol(True)))

    def test_bound_to_exact_release(self):
        release = SimpleNamespace(version=pins.VERSION, header=dict(revision=pins.CONTROLLER),
                                  linux=dict(sha256=pins.EXECUTABLE))
        with patch("subprocess.Popen", side_effect=AssertionError("replay started Bolt")):
            result = check_release10.recovery_check(release, self.log.read_bytes())
        self.assertEqual((result["trials"], result["turns"], result["sessions"]), (100, 5000, 10000))
        release.linux["sha256"] = "1" * 64
        with self.assertRaises(ValueError):
            check_release10.recovery_check(release, self.log.read_bytes())

    def test_missing_response_changed_frame_or_stale_timings(self):
        for case in ("truncated", "frame", "timing"):
            r = copy.deepcopy(self.data)
            if case == "truncated":
                r["samples"].pop()
            else:
                prompt = r["samples"][10]["arms"]["prompt"]
                if case == "frame":
                    prompt["output"]["sha256"] = "0" * 64
                else:
                    prompt["wall_ns"] = -1
            with self.subTest(case=case), self.assertRaises(ValueError):
                current.audit(r)

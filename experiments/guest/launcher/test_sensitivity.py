#!/usr/bin/env python3
"""Check synthetic arithmetic and the tiny public pilot. No Bolt runs."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sensitivity as study
from test_series import copy_public


class Sensitivity(unittest.TestCase):
    def test_order_and_influence(self):
        # Inputs are check/task pairs of wall time, receipt time and first creation.
        blocks = [[((10, 8), (9, 7), (2, 3)), ((12, 13), (10, 11), (5, 4))],
                  [((8, 9), (7, 6), (2, 2)), ((16, 8), (14, 8), (4, 5))]]
        report = study.describe(blocks)
        self.assertEqual(report["omit_one_block_wall_p50"], [(9/8 + 8/16)/2, (8/10 + 13/12)/2])
        self.assertEqual(report["balanced_quartets"], dict(
            count=2, faster=2, task_over_check=dict(p50=(21/22 + 17/24)/2, p95=21/22)))
        self.assertEqual(report["task_first_create_no_faster"], dict(count=3, faster_through_exit=2))
        self.assertEqual(report["paired_receipt"]["p50"], (7/9 + 6/7)/2)
        with self.assertRaises(ValueError):
            study.describe([blocks[0][1:], blocks[1]])

    def test_signed_sums(self):
        ordinary = dict(wall_us=100, initial_create_us=15, repeated_create_us=30, management_us=5,
                        attach_us=40)
        retained = dict(wall_us=90, initial_create_us=20, repeated_create_us=0, management_us=15,
                        attach_us=48)
        result = study.totals(dict(per_check=ordinary, per_task=retained))
        self.assertEqual(result["components"], dict(initial_create_us=-5, repeated_create_us=30,
                         management_us=-10, attach_us=-8, remainder_us=3))
        self.assertEqual((result["check_minus_task_us"], result["task_over_check"]), (10, 0.9))

    def test_audit_first(self):
        with tempfile.TemporaryDirectory() as where:
            roots = [Path(where)/name for name in ("a", "b")]
            for path, variant in zip(roots, ("", "new"), strict=True):
                copy_public(HERE/"pilots"/"lanes", path, variant)
            with patch.object(study.series, "BLOCKS", 2), patch.object(study.series, "PAIRS", 2):
                result = study.replay(roots)
                self.assertEqual(result["balanced_quartets"]["count"], 2)
                self.assertEqual(result["omit_one_block_wall_p50"], [result["paired_wall"]["p50"]] * 2)
                (roots[1]/"0-per_task"/"explain.jsonl").write_bytes(b"{}\n")
                with self.assertRaises(study.Invalid):
                    study.replay(roots)


if __name__ == "__main__":
    unittest.main()

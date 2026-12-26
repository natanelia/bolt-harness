"""Test matching by cycle and the distinction between output and shutdown."""
import unittest

from compare_phases import elapsed, summarize


def sample(delivery, exit_time, artifact=None):
    row = dict(first_ns=5, evidence_ns=9, wall_ns=exit_time)
    if artifact is None:
        return elapsed(dict(row, answer_ns=delivery), "answer_ns")
    return elapsed(dict(row, result_ns=delivery, artifact_ns=artifact), "result_ns")


class PhaseTests(unittest.TestCase):
    def test_output_delayed_until_after_exit(self):
        s = summarize({"bolt": {1: sample(20, 18), 2: sample(30, 105)}})["bolt"]
        self.assertEqual(s["delivered_after_exit"], 1)
        self.assertEqual(s["exit_minus_delivery_ns"], dict(n=2, p50=-2, p95=75))
        self.assertEqual(s["first_pct"]["p95"], 25)
        self.assertNotIn("artifact_ns", s)

    def test_pair_by_cycle(self):
        rows = {"bolt": {1: sample(10, 11, 15), 2: sample(40, 43, 55)},
                "peer": {2: sample(40, 60, 64), 1: sample(15, 18, 23)}}
        other = summarize(rows)["peer"]
        self.assertEqual(other["paired_delivered_ns"]["bolt_earlier"], 1)
        self.assertEqual(other["paired_delivered_ns"]["peer_minus_bolt"], dict(n=2, p50=0, p95=5))
        self.assertEqual(other["paired_artifact_ns"]["peer_minus_bolt"], dict(n=2, p50=8, p95=9))
        del rows["peer"][2]
        with self.assertRaisesRegex(ValueError, "Mismatched cycles"):
            summarize(rows)

    def test_incomplete(self):
        with self.assertRaisesRegex(ValueError, "No measured trials"):
            summarize({"bolt": {}})
        with self.assertRaisesRegex(ValueError, "Missing result"):
            sample(0, 8)


if __name__ == "__main__":
    unittest.main()

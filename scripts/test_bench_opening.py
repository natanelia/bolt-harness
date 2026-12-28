"""Offline integrity checks for the opening protocols and their grades."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_opening as first
from bench_finish import trial as second
from bench_guided import trial as brief

ARCHIVE = first.HERE.parents[1] / "evidence/development/opening"
ARMS = ((first, "opening"), (second, "finish"), (brief, "guided"))


class OpeningEvidence(unittest.TestCase):
    def test_scripted_deliveries_are_precise_but_not_verified(self):
        for lab, version in ARMS:
            with self.subTest(version=version), patch("subprocess.Popen", side_effect=AssertionError):
                rows = lab.audit(ARCHIVE/f"{version}-scripted.jsonl", "scripted")
                summary = lab.summary(rows)
                self.assertEqual(summary["attempts"], 12)
                self.assertEqual(summary["status"], {"answered": 6, "partial": 6})
                self.assertEqual((summary["exact_answers"], summary["exact_saves"]), (6, 6))
                self.assertEqual(summary["new_delivered"], 4)
                self.assertEqual(summary["reported"]["local_requests"], 18)

    def test_report_all_model_outcomes_including_missing_usage_and_unsaved_work(self):
        rows = {}
        for ref, study, variant, expected in (
            (first, "opening", "ordinary", (0, 0, 0, 26, 27)),
            (first, "opening", "guided", (2, 6, 0, 25, 25)),
            (first, "opening", "choices", (2, 6, 0, 26, 26)),
            (second, "finish", "choices", (2, 2, 0, 20, 20)),
            (brief, "guided", "choices", (2, 0, 0, 18, 18)),
        ):
            with self.subTest(study=study, variant=variant), patch("subprocess.Popen", side_effect=AssertionError):
                sample = ref.audit(ARCHIVE/f"{study}-{variant}.jsonl", variant)
                rows[study, variant] = sample
                result = ref.summary(sample)
                counts = result["reported"]
                self.assertEqual((result["exact_answers"], sum(r["grade"]["exact_patch"] for r in sample),
                                  result["exact_saves"], counts["reported_turns"], counts["local_requests"]), expected)
                self.assertEqual(result["complete"], expected[-1] == expected[-2])
        first.compare(rows["opening", "guided"], rows["opening", "choices"])
        with self.assertRaisesRegex(ValueError, "mismatch"):
            first.compare(rows["finish", "choices"], rows["guided", "choices"])

    def test_equal_goals_do_not_guarantee_identical_opening_bytes(self):
        a = first.audit(ARCHIVE/"opening-scripted.jsonl")
        b = second.audit(ARCHIVE/"finish-scripted.jsonl")
        first.compare(a, a[::-1])
        with self.assertRaisesRegex(ValueError, "mismatch"):
            first.compare(a, b)
        with self.assertRaisesRegex(ValueError, "identity"):
            first.audit(ARCHIVE/"finish-scripted.jsonl")
        with self.assertRaisesRegex(ValueError, "identity"):
            second.audit(ARCHIVE/"opening-scripted.jsonl")

    def test_opening_receipt_cannot_claim_a_different_check_or_patch(self):
        for lab, version in ARMS:
            original = list(map(json.loads, (ARCHIVE/f"{version}-scripted.jsonl").read_bytes().splitlines()))
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"records"
                for mutate in (
                    lambda r: r[0]["config"].update(guide=True),
                    lambda r: r[0]["config"].update(peer="a"*64),
                    lambda r: r[0]["config"].update(binary="a"*64),
                    lambda r: r[1]["actions"][0].update(read="a"*64),
                    lambda r: r[1]["actions"][0].update(bytes=0),
                    lambda r: r[2]["actions"][0].update(op="finish-change"),
                    lambda r: r[2].update(id=r[1]["id"]),
                    lambda r: r[2].update(status="verified"),
                    lambda r: r[2].update(patch="a"*64),
                    lambda r: r[-1]["summary"].update(exact_answers=12),
                ):
                    rows = deepcopy(original)
                    mutate(rows)
                    data = b"".join(map(lab.wire, rows[:-1]))
                    rows[-1]["digest"] = lab.sha(data)
                    path.write_bytes(data + lab.wire(rows[-1]))
                    with self.subTest(protocol=version, line=mutate.__code__.co_firstlineno):
                        with self.assertRaises(ValueError):
                            lab.audit(path, "scripted")
                path.write_bytes(b"".join(map(lab.wire, original[:-1])))
                with self.assertRaises(ValueError):
                    lab.audit(path)


if __name__ == "__main__":
    unittest.main()

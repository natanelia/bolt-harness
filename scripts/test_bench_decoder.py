"""Replay the offline project decoder trial without model access."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_decoder as lab

ARCHIVE = lab.HERE.parents[1]/"evidence/development/decoder"


class Choices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch")):
            cls.scripted = lab.audit(ARCHIVE/"scripted.jsonl", "scripted")
            cls.choices = lab.audit(ARCHIVE/"choices.jsonl", "choices")
            cls.ordered = lab.audit(ARCHIVE/"ordered.jsonl", "ordered")

    def test_exact_results_and_no_overclaim(self):
        self.assertEqual([r["status"] for r in self.scripted if r["task"] == "fix"], ["partial"] * 4)
        self.assertTrue(all(r["grade"]["delivered"] for r in self.scripted))
        report = lab.project.summary(self.choices)
        self.assertEqual(report["attempts"], 8)
        self.assertEqual((report["exact_answers"], report["exact_saves"]), (1, 0))
        self.assertEqual(report["reported"]["local_requests"], report["reported"]["reported_turns"])

    def test_pairs_require_equal_initial_bytes(self):
        lab.paired(self.choices, self.scripted[::-1])
        lab.paired(self.choices, self.ordered)
        report = lab.project.summary(self.ordered)
        self.assertEqual((report["exact_answers"], report["exact_saves"]), (0, 0))
        self.assertFalse(report["complete"])
        self.assertEqual(report["reported"]["local_requests"] - report["reported"]["reported_turns"], 1)
        replacement = deepcopy(self.choices)
        replacement[0]["actions"][0]["initial"] = "a"*64
        for group in (replacement, self.choices[1:], self.choices[::-1] + self.choices[:1]):
            with self.assertRaisesRegex(ValueError, "Unequal"):
                lab.paired(group, self.choices)

    def test_different_arms_cannot_be_substituted(self):
        with self.assertRaises(ValueError):
            lab.audit(ARCHIVE/"scripted.jsonl", "choices")
        with self.assertRaises(ValueError):
            lab.audit(ARCHIVE/"choices.jsonl", "ordered")

    def test_reject_changes_even_with_recomputed_digest(self):
        original = list(map(json.loads, (ARCHIVE/"choices.jsonl").read_bytes().splitlines()))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"records"
            for mutate in (
                lambda r: r[0]["config"].update(guide=False),
                lambda r: r[0]["config"].update(peer="a"*64),
                lambda r: r[0]["config"].update(cpu=[2,3]),
                lambda r: r[1].update(id=r[2]["id"]),
                lambda r: r[1].update(status="verified", exit=0),
                lambda r: r[1].update(elapsed_us=r[1]["wall_us"]+1),
                lambda r: r[1]["local"][0].update(first_byte_us=r[1]["local"][0]["us"]+1),
                lambda r: r[1]["actions"][0].update(extra=1),
                lambda r: r[1]["usage"].update(local_requests=0),
                lambda r: r[1].update(unresolved=1),
                lambda r: r[1]["scope"][0].update(editable=True),
                lambda r: r[-2]["grade"].update(delivered=False),
                lambda r: r[-1]["summary"].update(attempts=1),
                lambda r: r.pop(1),
            ):
                rows = deepcopy(original)
                mutate(rows)
                data = b"".join(map(lab.wire, rows[:-1]))
                rows[-1]["digest"] = lab.sha(data)
                path.write_bytes(data + lab.wire(rows[-1]))
                with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                    lab.audit(path, "choices")


if __name__ == "__main__":
    unittest.main()

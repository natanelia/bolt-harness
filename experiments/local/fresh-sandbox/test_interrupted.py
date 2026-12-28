"""An interrupted sandbox trial must retain its missing cost and failed delivery."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import interrupted as study
from worker import InvalidMethod


class Interrupted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trial = study.load()

    def test_original_grades_with_all_attempts(self):
        arms = study.replay(*self.trial)
        self.assertEqual(set(arms), {"ordinary", "candidate"})
        for arm in arms.values():
            self.assertEqual(arm["chats"] + arm["missing"], 8)
            self.assertFalse(arm["complete"])
        self.assertEqual(arms["ordinary"]["delivered"], 0)
        candidate = arms["candidate"]
        self.assertEqual(candidate["delivered"], 3)
        self.assertEqual(candidate["cases"]["05"], "wrong_draft")
        self.assertEqual(candidate["cases"]["08"], "unfinished")
        self.assertEqual(candidate["cases"]["07"], "lost")
        self.assertEqual(candidate["downgrades"], 7)

    def test_lost_row_never_becomes_evidence(self):
        for changes in (dict(delivered=True), dict(case="05"), dict(task_us=0), dict(downgrade=True)):
            trial = deepcopy(self.trial)
            trial[1][13].update(changes)
            with self.assertRaises(InvalidMethod):
                study.replay(*trial)
        for row in (0, 13, 15):
            trial = deepcopy(self.trial)
            trial[1].pop(row)
            with self.assertRaises(InvalidMethod):
                study.replay(*trial)

    def test_mixed_reordered_or_unconfirmed_records_cannot_count(self):
        for key in ("originals", "downgrade"):
            trial = deepcopy(self.trial)
            trial[1][14][key] = False
            with self.assertRaises(InvalidMethod):
                study.replay(*trial)
        trial = deepcopy(self.trial)
        trial[1][14], trial[1][15] = trial[1][15], trial[1][14]
        with self.assertRaises(InvalidMethod):
            study.replay(*trial)


if __name__ == "__main__":
    unittest.main()

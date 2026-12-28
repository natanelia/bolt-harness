"""Always count incorrect writes alongside correct deliveries."""
from pathlib import Path
import unittest

import run


HERE = Path(__file__).resolve().parent
PIN = "2f33db5a76eb3ea4d8424c1bfbb3820fd5fabb43fc8d087a135b045c85eb0bdf"


class Trial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = run.replay(HERE / "paired.jsonl", run.load_controls(HERE / "scripted.jsonl"), PIN)
        cls.totals = run.summary(cls.pairs)

    def test_delivery_and_missing_data(self):
        original = self.totals["guided"]
        compact = self.totals["candidate"]
        self.assertEqual((original["delivered"], original["model_usage_reports"], original["decode_calls"]), (0, 25, 26))
        self.assertEqual((compact["delivered"], compact["model_usage_reports"], compact["decode_calls"]), (7, 12, 12))
        self.assertEqual((compact["exact_answers"], compact["exact_saves"]), (3, 4))
        self.assertFalse(original["complete"])
        self.assertTrue(compact["complete"])

    def test_bad_saves_block_the_shortcut(self):
        for arm, count, errors in (("guided", 0, set()), ("candidate", 6, {"c04", "c12"})):
            saved = [x["observation"] for x in self.pairs if x["arm"] == arm and x["observation"]["saved"]]
            self.assertEqual(len(saved), count)
            self.assertEqual({r["case"] for r in saved if not r["grade"]["delivered"]}, errors)
            self.assertTrue(all(r["host_changes"] and r["status"] == "partial" for r in saved))


if __name__ == "__main__":
    unittest.main()

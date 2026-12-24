"""Check the timing evidence offline. No synthetic server or account needed."""
import json
import unittest

from compare import ROOT, distribution


class NoticeTiming(unittest.TestCase):
    def test_completed_trials_and_negative_controls(self):
        data = json.loads((ROOT/"evidence/development/first-text.json").read_bytes())
        self.assertEqual("bolt.receiving/1", data["schema"])
        self.assertEqual({"busy":4,"tool":6,"lost":6,"different_text":6},
                         {r["case"]:r["exit"] for r in data["controls"]})
        for row in data["controls"]:
            self.assertEqual(row["case"] in ("lost","different_text"),row["notice_ns"] is not None)
        for key in ("unit","driver","peer","fixture"):
            self.assertRegex(data[key],r"^[0-9a-f]{64}$")
        self.assertEqual(200,len(data["trials"]))
        self.assertEqual({"terminal","json"}, {s["output"] for s in data["warmup"]})
        for arm in ("terminal","json"):
            condition = [s for s in data["trials"] if s["output"]==arm]
            self.assertEqual(list(range(1,101)),[s["trial"] for s in condition])
            self.assertEqual(data["summary_ns"][arm],distribution([s["notice_ns"] for s in condition]))
            for sample in condition:
                self.assertEqual(("fix",0),(sample["case"],sample["exit"]))
                self.assertTrue(0 < sample["notice_ns"] < sample["elapsed_ns"])
                if arm=="json":
                    self.assertTrue(0 <= sample["first_text_us"]*1000 < sample["elapsed_ns"])


if __name__=="__main__":
    unittest.main()

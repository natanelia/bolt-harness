"""Offline receipt checks. Never import the CPython fixture or run a guest."""
from copy import deepcopy
import json
import unittest

import check_dedent as demo


FOLDER = demo.ROOT / "evidence/development/cpython"


def events(name):
    return demo.terminal((FOLDER/(name+".jsonl")).read_bytes())


class DedentEvidence(unittest.TestCase):
    def test_examples_and_durable_regression_outcomes(self):
        demo.inputs()
        report = json.loads((FOLDER/"report.json").read_bytes())
        self.assertEqual(demo.PINNED, report["files"])
        self.assertIsNone(report["human_review"]["duration_ms"])
        self.assertFalse(report["inference"])
        cases = {}
        for name in ("repair", "codex", "upstream", "collapse", "stale"):
            r = cases[name] = demo.inspect(events(name), name)
            row = report["attempts"][name]
            self.assertEqual(row, demo.brief(r, row["wall_us"]))
            if name != "stale":
                self.assertEqual(r, events(name+".trace")[-1]["receipt"])
        demo.compare_results(cases)
        review = events("review")
        self.assertEqual(cases["repair"], review[-1]["receipt"])
        patch = "".join(e["part"] for e in review if e["event"] == "patch")
        self.assertEqual((demo.FIXTURE/"codex.patch").read_bytes(), patch.encode())
        delivery = events("export")[-1]["result"]
        self.assertTrue(delivery["verified"])
        self.assertEqual(cases["repair"]["candidate"], delivery["revision"])

    def test_missing_and_changed_evidence_cannot_certify_the_repair(self):
        original = events("repair")
        evidence = [i for i, e in enumerate(original) if e.get("operation") == "evidence"]
        for pos in evidence:
            bad = deepcopy(original)
            del bad[pos]
            with self.assertRaises(ValueError):
                demo.inspect(bad, "repair")
        for field, value in [("skips", 1), ("total", 15), ("passed", 16), ("failures", [])]:
            bad = deepcopy(original)
            bad[evidence[1]]["data"][field] = value
            with self.assertRaises(ValueError):
                demo.inspect(bad, "repair")
        for field, value in [("unresolved_effects", ["unknown"]), ("host_changes", True),
                             ("contract", "b"*64), ("candidate", "c"*64), ("answer", "")]:
            bad = deepcopy(original)
            bad[-1]["receipt"][field] = value
            with self.assertRaises(ValueError):
                demo.inspect(bad, "repair")

    def test_same_revision_or_different_observations_are_not_a_cross_check(self):
        for bad_identity in (True, False):
            cases = {name: demo.inspect(events(name), name)
                     for name in ("repair", "codex", "upstream", "collapse", "stale")}
            if bad_identity:
                cases["upstream"]["candidate"] = cases["repair"]["candidate"]
            else:
                cases["upstream"]["after"]["observed_digest"] = "d"*64
            with self.assertRaises(ValueError):
                demo.compare_results(cases)


if __name__ == "__main__":
    unittest.main()

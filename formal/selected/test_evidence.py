"""Fast structural checks on the archived results. Does not start either engine."""
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import conform
import moved
import verify


class Evidence(unittest.TestCase):
    def test_checked_graphs_and_counterexamples(self):
        report = json.loads(verify.REPORT.read_text())
        self.assertEqual(report["revision"], verify.BASE)
        self.assertEqual(report["hashes"], verify.bindings())
        engines = report["engines"]
        self.assertEqual({k: v["version"] for k, v in engines.items()},
                         {"tlc": "1.8.0", "tla-ts": "0.0.24"})
        checked = engines["tlc"]["variants"]
        self.assertEqual(checked, engines["tla-ts"]["variants"])
        self.assertEqual(set(checked), {"shipped", "post_journal", "moved_guard"})
        for name, (generated, distinct, depth) in verify.GRAPHS.items():
            row = checked[name]
            generated_cases = list(verify.variants(name))
            self.assertEqual(len(row), len(generated_cases))
            self.assertEqual(row["graph"], dict(generated=generated, distinct=distinct, depth=depth))
            for label, _, _, rule in generated_cases[1:]:
                self.assertEqual(row[label]["violated"], rule)
                self.assertIn(row[label]["steps"], range(2, depth+2))
            self.assertEqual(row["DuringSend"]["steps"], 14)
            if name == "shipped":
                self.assertEqual(row["DuringJournal"]["steps"], 14)
            else:
                self.assertEqual(row["remove_rescan"]["violated"], "PostGuard")
                for file in "ABC":
                    self.assertEqual(row["Blocked" + file]["steps"], 12)

    def test_moved_guard(self):
        row = json.loads(moved.OUT.read_text())
        moved.check_record(row)
        self.assertEqual(row["binary"], "9f3f260087d5dd035aae19f0d977e54aa08936cc333831c16bd62cdc361207ba")
        for engine in ("tlc", "tla-ts"):
            row["results"][engine]["lateAnswer"] = 13
        with self.assertRaises(ValueError):
            moved.check_record(row)

    def test_handshakes_and_receipts(self):
        report = json.loads(conform.CAPTURE.read_text())
        rows, _ = conform.cases()
        self.assertEqual(sum(t["decisions"] for t in report["traces"].values()), 20)
        self.assertEqual({k for k,v in rows.items() if v["nonce_only"]}, conform.INTERRUPTS)
        for cause in conform.INTERRUPTS:
            row = rows[cause]
            self.assertEqual(row["stages"], ["inspect", "inspect", "context", "authorize"])
            self.assertEqual(row["decisions"], 0)
            self.assertEqual(row["exit"], 130 if cause == "stop" else 5 if cause.startswith("edit") else 2)
        self.assertEqual(rows["missing"]["stages"], ["inspect", "inspect"])
        self.assertEqual(rows["missing"]["last"], "Blocked")
        self.assertEqual(rows["late"]["decisions"], 1)
        self.assertEqual(rows["late"]["exit"], 5)

    def test_replays_and_rejected_traces(self):
        report = json.loads(conform.REPORT.read_text())
        self.assertEqual(report["inputs"], conform.graph()["inputs"])
        matched = report["results"]["tlc"]
        self.assertEqual(matched, report["results"]["tla-ts"])
        cases, wrong = conform.cases()
        self.assertEqual((len(cases), len(wrong)), (16, 3))
        self.assertEqual(set(matched), set(cases) | set(wrong))
        self.assertEqual({k for k,v in matched.items() if v == "unreachable"}, set(wrong))
        for key, (name, altered) in wrong.items():
            self.assertNotEqual(conform.condition(name, cases[name]), conform.condition(name, altered), key)
        self.assertRaises(KeyError, conform.condition, "pair", dict(cases["pair"], stages=["unknown"]))


if __name__ == "__main__":
    unittest.main()

"""Negative controls for the shared memory admission measurements."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bench_pool import ARMS, SEED, audit, schedule


class PoolTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "run.jsonl"
        self.records = [dict(schema="bolt.admission/1", seed=SEED, workers=3,
                             slots=2, cycles=2, limit=192, driver="a"*64,
                             binaries={k: str(i)*64 for i, k in enumerate(ARMS)})]
        for n, arm in schedule(2):
            rows = [dict(begin=0, ready=4, end=10, status="answered", peers=1),
                    dict(begin=1, ready=2, end=7, status="answered", peers=0),
                    dict(begin=2, ready=6, end=9, status="capacity")]
            if arm == "control":
                rows[0] = dict(begin=0, ready=4, end=10, status="busy")
                rows[2]["status"] = "busy"
            self.records.append(dict(trial=n, arm=arm, rows=rows))
        self.records.append(dict(end={}))

    def check(self):
        self.path.write_text("".join(json.dumps(record) + "\n" for record in self.records))
        with patch("builtins.print"):
            return audit(self.path)

    def change(self, arm):
        return next(r["rows"] for r in self.records[1:-1] if r["trial"] == 1 and r["arm"] == arm)

    def test_warmup_excluded_and_busy_distinct_from_full(self):
        outcome = self.check()
        self.assertEqual(outcome["control"], dict(answered=2, busy=4, capacity=0, full=0))
        self.assertEqual(outcome["candidate"], dict(answered=4, busy=0, capacity=2, full=2))

    def test_oversubscribed(self):
        self.change("candidate")[2].update(status="answered", peers=2)
        with self.assertRaises(ValueError):
            self.check()

    def test_false_capacity(self):
        self.change("control")[0]["status"] = "capacity"
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_live_lease(self):
        self.change("candidate")[0]["peers"] = 0
        with self.assertRaises(ValueError):
            self.check()

    def test_release_before_all_attempts(self):
        self.change("candidate")[1]["end"] = 3
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_batch(self):
        self.records[2] = self.records[1]
        with self.assertRaises(ValueError):
            self.check()

    def test_truncated(self):
        self.records.pop()
        with self.assertRaises(ValueError):
            self.check()


if __name__ == "__main__":
    unittest.main()

"""Audit controls do not require a terminal, model, or source tree."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paired as p


class Checks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "mock.jsonl"
        self.rows = [dict(schema="bolt.folder-pair/1", rounds=2, seed=p.SEED, files=p.N,
                          file_bytes=p.SIZE, source=p.source(), binaries=dict(zip(p.TAGS, ("a"*64, "b"*64))),
                          inference=False)]
        for i, order in enumerate([p.TAGS, *p.schedule(2)]):
            for tag in order:
                queries = [dict(cpu_ns=1000, wall_ns=10**6 * (1 if tag == "reuse" and j and i else 2),
                                answer=p.signature(i, j)) for j in (0, 1)]
                self.rows.append(dict(round=i, tag=tag, queries=queries, pss_kib=100, hwm_kib=500))

    def write(self, rows):
        raw = b"".join(map(p.encode, rows))
        self.path.write_bytes(raw + p.encode(dict(sha256=sha256(raw).hexdigest(), throttled_periods=0)))

    def test_unequal_warmup_excluded(self):
        self.write(self.rows)
        result = p.audit(self.path)
        self.assertEqual(result["repeat"]["faster"], 2)
        self.assertEqual(result["first"]["faster"], 0)
        self.assertEqual(result["both"]["paired_multiplier_p50"], 0.75)
        self.assertEqual(result["reuse"]["repeat_wall_ms"], [1, 1])

    def test_changed_capture_is_rejected(self):
        self.write(self.rows)
        self.path.write_bytes(self.path.read_bytes().replace(b'"hwm_kib":500', b'"hwm_kib":510', 1))
        with self.assertRaises(ValueError):
            p.audit(self.path)

    def test_incomplete_or_bad_trial_is_rejected_even_with_matching_digest(self):
        for change in (lambda x: x.pop(), lambda x: x[1].update(round=2),
                       lambda x: x[3]["queries"].pop(), lambda x: x[0].update(inference=True),
                       lambda x: x[-1]["queries"][0].update(answer=x[-1]["queries"][1]["answer"]),
                       lambda x: x[-1].update(pss_kib=0)):
            rows = deepcopy(self.rows)
            change(rows)
            self.write(rows)
            with self.assertRaises(ValueError):
                p.audit(self.path)

    def test_expected_rows_include_order_and_absence(self):
        cmd, rows = p.question(1, 1, "F")
        self.assertIn('["ID0201","ID4568","absent"]', cmd)
        self.assertEqual(rows[2], "f0201.py:2 ID0201'")
        self.assertEqual(rows[4], "f4568.py:2 ID4568'")
        self.assertEqual(rows[5], "absent · 0 matches")


if __name__ == "__main__":
    unittest.main()

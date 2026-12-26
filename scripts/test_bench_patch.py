"""Negative controls for paired Rust command results."""
import json
from pathlib import Path
import tempfile
import unittest

import bench_patch as lab


class PairedPatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name)/"rows"
        self.start = dict(schema=lab.SCHEMA, seed=lab.SEED, samples=1, system="Linux", storage="ram",
                          inputs=lab.specification(), driver="0"*64, launcher="1"*64, started_ns=1,
                          tools={a: dict(version="bh test", sha256=k*64, revision=k*40, bytes=11)
                                 for a, k in zip(lab.ARMS, "ab")})
        self.rows = []
        for i, name, arm in lab.order(1):
            counters = dict(wall_ns=14000, cpu_us=3, maxrss_kib=899,
                            minor_faults=61, voluntary_switches=0, forced_switches=2)
            self.rows.append(dict(pair=i, workload=name, arm=arm, repair=counters,
                                  export=counters.copy(), eligible_us=10, passed=True,
                                  evidence=lab.sha(lab.compact(lab.expected(name)))))
        self.end = dict(unchanged=True, finished_ns=1515)

    def audit(self):
        self.log.write_text("".join(json.dumps(r)+"\n" for r in [self.start, *self.rows, self.end]))
        return lab.audit(self.log)[1]

    def test_pairs_exclude_the_warmup(self):
        data = self.audit()
        self.assertEqual(len(data), len(lab.CASES)*2)
        self.assertTrue(all(len(v) == 1 and v[0]["pair"] == 1 for v in data.values()))

    def test_incomplete_trial_cannot_contribute(self):
        original = self.rows[-1]
        for change in [dict(evidence="c"*64), dict(passed=False), dict(eligible_us=99),
                       dict(export={}), dict(repair=dict(original["repair"], maxrss_kib=0))]:
            self.rows[-1] = {**original, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.audit()
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.audit()

    def test_same_pair_twice_and_changed_tree_both_fail(self):
        self.end["unchanged"] = False
        with self.assertRaises(ValueError):
            self.audit()
        self.end["unchanged"] = True
        self.rows[1] = self.rows[0]
        with self.assertRaises(ValueError):
            self.audit()

    def test_wrong_inputs_and_build_are_rejected(self):
        self.start["inputs"] = {}
        with self.assertRaises(ValueError):
            self.audit()
        self.start["inputs"] = lab.specification()
        self.start["tools"]["trial"]["revision"] = "main"
        with self.assertRaises(ValueError):
            self.audit()

    def test_opposite_coordinates_and_missing_newlines(self):
        pair = lab.fixture("crlf")
        self.assertIn(b"@@ -11999,4 +11999,4 @@\n", pair.patch)
        self.assertEqual(pair.patch.count(b"\\ No newline at end of file\n"), 2)
        self.assertIn(b"+export const ink = 'Grey';\n", pair.inverse)
        self.assertEqual(lab.fixture("separate").patch.count(b"@@ -"), 2)
        self.assertEqual(lab.fixture("blank").source.count(b"\n"), 130002)


if __name__ == "__main__":
    unittest.main()

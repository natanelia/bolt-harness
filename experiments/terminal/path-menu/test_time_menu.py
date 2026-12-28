"""Audit the menu trial with resealed negative controls."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import time_menu as m


class Timing(unittest.TestCase):
    def setUp(self):
        part = TemporaryDirectory()
        self.addCleanup(part.cleanup)
        self.path = Path(part.name)/"run.jsonl"
        self.head = dict(schema=m.SCHEMA, source=m.dependencies(), binaries=dict(first="a1"*32, candidate="b1"*32),
                         rounds=2, time=300, seed=m.SEED, cpu=m.CPU, host="x86_64", hz=100, small=1,
                         large=8192, model_calls=0, cache="warm", dwell_ms=30, width=114)
        self.end = dict(end=400, throttled=0, originals_unchanged=True)
        self.rows = [
            dict(arm=arm, trial=i, ns={k: (100 if i == 0 else (2 if arm == "first" else 1))*1_000_000
                                      for k in m.METRICS},
                 ticks=1, threads=2, descriptors=3, pss_kib=2048, hwm_kib=3072)
            for i, labels in enumerate(m.order(2, m.ARMS)) for arm in labels]

    def seal(self):
        body = b"".join(m.encode(x) for x in [self.head, *self.rows])
        self.path.write_bytes(body + m.encode(dict(self.end, sha256=m.hashlib.sha256(body).hexdigest())))

    def reject(self):
        self.seal()
        with self.assertRaises(ValueError):
            m.audit(self.path)

    def test_exclude_the_warm_pair(self):
        self.seal()
        parsed = m.audit(self.path)
        self.assertEqual(parsed["typing"], dict(ms=[[2, 2], [1, 1]], ratio=.5, wins=2))
        self.assertEqual(parsed["first"]["total_cpu_ms"], 20)
        self.path.write_bytes(self.path.read_bytes().replace(b"2048", b"1024"))
        with self.assertRaises(ValueError):
            m.audit(self.path)

    def test_order_reversal(self):
        self.rows[-2:] = self.rows[-2:][::-1]
        self.reject()

    def test_no_omission_of_slow_commands(self):
        del self.rows[-1]["ns"]["all"]
        self.reject()

    def test_distinct_binaries(self):
        self.head["binaries"]["candidate"] = self.head["binaries"]["first"]
        self.reject()

    def test_disallow_inference_or_mutation(self):
        self.head["model_calls"] = 1
        self.reject()
        self.head["model_calls"] = 0
        self.end["originals_unchanged"] = False
        self.reject()

    def test_resource_scope(self):
        self.rows[-1]["descriptors"] = 0
        self.reject()

    def test_balanced(self):
        self.assertEqual(m.order(100, m.ARMS)[1:].count(m.ARMS), 50)
        self.assertEqual(m.order(100, m.ARMS[:1]), [("first",)]*101)


if __name__ == "__main__":
    unittest.main()

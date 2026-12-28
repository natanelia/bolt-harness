"""Small negative controls for the paired timing record."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure as m


class Evidence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.jsonl"
        self.head = dict(schema=m.SCHEMA, inputs=m.fingerprint(), binary="a1"*32, n=2, seed=m.SEED,
                         files=m.N, file_bytes=m.SIZE, host="x86_64", cpus=m.CORES, hz=100,
                         inference=False, start=15)
        self.trials = [
            dict(arm=arm, trial=i, queries=[dict(wall_ns=1000000, cpu_ticks=1,
                 response=m.digest(m.plan(arm, i, j, "FOLDER"))) for j in range(2)],
                 pss_kib=1, hwm_kib=1, threads=1, descriptors=2)
            for i, pair in enumerate(m.schedule(2)) for arm in pair
        ]
        self.end = dict(throttled=1, finish=30, model_calls=0, originals_unchanged=True)

    def save(self):
        prefix = b"".join(m.encode(row) for row in [self.head, *self.trials])
        self.path.write_bytes(prefix + m.encode(dict(self.end, sha256=m.hashlib.sha256(prefix).hexdigest())))

    def rejects(self):
        self.save()
        with self.assertRaises(ValueError):
            m.audit(self.path)

    def test_exclude_warmup_and_bind_seal(self):
        self.trials[0]["queries"][0]["wall_ns"] = 5000000
        self.save()
        self.assertEqual(m.audit(self.path)["first"]["ms"], [[1, 1], [1, 1]])
        self.path.write_bytes(self.path.read_bytes().replace(b"5000000", b"4000000"))
        with self.assertRaises(ValueError):
            m.audit(self.path)

    def test_repeated_order_rejected_even_if_resealed(self):
        self.trials[-2:] = self.trials[2:4]
        self.rejects()

    def test_response_from_other_walk(self):
        self.trials[1]["queries"][1]["response"] = self.trials[1]["queries"][0]["response"]
        self.rejects()

    def test_omitted_worker_activity(self):
        self.trials[2]["queries"][0]["cpu_ticks"] = -1
        self.rejects()

    def test_unexpected_model_or_project_activity(self):
        self.end["model_calls"] = 1
        self.rejects()
        self.end.update(model_calls=0, originals_unchanged=False)
        self.rejects()

    def test_order_balanced_for_full_trial(self):
        arms = m.schedule(100)[1:]
        self.assertEqual(arms.count(m.ARMS), 50)
        self.assertEqual(arms.count(m.ARMS[::-1]), 50)


if __name__ == "__main__":
    unittest.main()

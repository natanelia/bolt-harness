"""A shorter repeated lookup still needs a full source read and an identical result."""
import copy
import hashlib
import json
from pathlib import Path
import random
import tempfile
import unittest

import bench_lookups as lab


class RecheckMeasurements(unittest.TestCase):
    def test_valid_and_invalid_parameters(self):
        for total, files in [(64, 1), (128, 128), (8192, 1024), (4096, 8192)]:
            self.assertTrue(lab.valid(total, files, 1))
        for total, files in [(63, 1), (65, 1024), (128, 0), (128, 16), (32769, 1)]:
            self.assertFalse(lab.valid(total, files, 100))

    def test_answers_and_read_volumes_are_paired(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            for count in (1, 128):
                k = 64
                header = dict(kib=k, files=count, cycles=2, seed=lab.SEED, schema=lab.SCHEMA,
                              fixture=lab.fixture(k, count), executables={a:a for a in lab.ARMS})
                steps = [name for name, _, _ in lab.commands(k, count)]
                rows, order = [], random.Random(lab.SEED)
                for trial in range(header["cycles"]+1):
                    for arm in order.sample(lab.ARMS, len(lab.ARMS)):
                        def reads(step):
                            if step in lab.NAMES:
                                return 1024
                            return 1024+k*1024*(2 if arm == "baseline" or step == "first" else 1)
                        rows.append(dict(trial=trial, arm=arm, rchar={s:reads(s) for s in steps},
                                         ns={s:1000+trial for s in steps},
                                         output={s:hashlib.sha256(s.encode()).hexdigest() for s in steps},
                                         process=dict(Pss=5000, threads=1, fds=4)))
                end = dict(summary=lab.summary(rows, count), final={})

                def replay(samples):
                    path.write_text("".join(json.dumps(v)+"\n" for v in [header, *samples, end]))
                    return lab.audit(path, verbose=False)

                self.assertEqual(replay(rows), end["summary"])
                for group, name, forged in [("rchar", "first", k*1024), ("rchar", "miss", k*1024-1),
                                             ("rchar", "middle", k*2048), ("ns", "late", 0),
                                             ("output", "middle", "mismatch")]:
                    damaged = copy.deepcopy(rows)
                    next(r for r in damaged if r["trial"] == 2 and r["arm"] == "candidate")[group][name] = forged
                    with self.subTest(group=group, name=name, files=count), self.assertRaises(ValueError):
                        replay(damaged)
                header["baseline_reuses"] = True
                with self.assertRaises(ValueError):
                    replay(rows)
                equal = copy.deepcopy(rows)
                for r in equal:
                    if r["arm"] == "baseline":
                        for step in lab.QUERIES[1:]:
                            r["rchar"][step] -= k*1024
                self.assertEqual(replay(equal), end["summary"])
                header["baseline_reuses"] = "yes"
                with self.assertRaises(ValueError):
                    replay(equal)


if __name__ == "__main__":
    unittest.main()

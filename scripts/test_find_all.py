"""A faster search is only comparable with the required answers and scopes."""
import copy
import hashlib
import json
from pathlib import Path
import random
import tempfile
import unittest

import bench_find_all as lab


class QueryTrials(unittest.TestCase):
    def test_equal_locations_and_complete_rechecks(self):
        for files, codex in [(1, True), (128, False)]:
            kib = 64
            terms = lab.targets(kib, files)
            self.assertEqual(sum(bool(v) for v in terms.values()), 3)
            self.assertEqual(lab.reference(terms, terms).count(b" matches"), 4)
            self.assertEqual(lab.reference(terms, terms),
                             b"".join(lab.reference(terms, [q]) for q in terms))
            for term, row in terms.items():
                if row:
                    filename, line, offset, text = row
                    self.assertEqual(offset, (line-1)*lab.WIDTH+len("export const "))
                    self.assertTrue(text.startswith(term))
                    self.assertEqual(filename, lab.name((int(term[5:])-1)*files//1024, files))
            expected = hashlib.sha256(lab.reference(terms, terms)).hexdigest()
            locations = lab.locations_digest(sorted((q, *v[:3]) for q,v in terms.items() if v))
            arms = lab.LOCAL+lab.DIRECT+(lab.CODEX if codex else ())
            tools = ["bolt", "rg"] + (["codex"] if codex else [])
            header = dict(schema=lab.SCHEMA, seed=lab.SEED, files=files, kib=kib, cycles=2, arms=arms,
                          fixture=lab.fixture(kib, files), results=terms, bolt_ready_ns=4,
                          codex_ready_ns=3 if codex else None, binaries={k:dict(sha256="f"*64) for k in tools})
            order = random.Random(lab.SEED)
            rows = []
            for trial in range(header["cycles"]+1):
                for arm in order.sample(arms, len(arms)):
                    r = dict(arm=arm, trial=trial, ns=5, output=locations)
                    if arm in lab.LOCAL:
                        count = 4 if arm == "four" else 1
                        r.update(output=expected, ns=count, revision="b"*12, calls_ns=[1]*count,
                                 reads=[131072]+[65536]*(count-1),
                                 process=dict(Pss=1, threads=2, fds=3, approx_hwm_kib=4))
                    rows.append(r)
            last = dict(after={}, complete=True, source=header["fixture"])
            with tempfile.TemporaryDirectory() as d:
                path = Path(d)/"run.jsonl"

                def replay(observations):
                    path.write_text("".join(json.dumps(r)+"\n" for r in (header,*observations,last)))
                    return lab.audit(path)

                good = replay(rows)
                self.assertEqual(good["four"]["group_wins"], 2)
                self.assertEqual(good["group"]["p95"], 1)
                for arm, key, value in [("group","reads",[65536]),("group","revision","a"*12),
                                        ("group","output","0"*64),("four","calls_ns",[4]),
                                        ("four","reads",[131072,65536,65536,65535]),
                                        ("rg4","output","a"*64),("rg1","trial",1)]:
                    bad = copy.deepcopy(rows)
                    next(r for r in bad if r["arm"] == arm and r["trial"] == 2)[key] = value
                    with self.subTest(arm=arm, key=key), self.assertRaises(ValueError):
                        replay(bad)


if __name__ == "__main__":
    unittest.main()

import json
from pathlib import Path
import random
import tempfile
import unittest

import bench_more as bench


class NextPageEvidence(unittest.TestCase):
    def test_every_page_is_complete_and_compared(self):
        size = 64*1024
        source = "".join(bench.source(n) for n in range(1, size//bench.WIDTH+1))
        header = dict(schema="bolt.next-page/1", seed=bench.SEED, page=bench.PAGE, bytes=size,
                      source=bench.hashlib.sha256(source.encode()).hexdigest(), cycles=2,
                      executables=dict.fromkeys(bench.ARMS, "a"*64), startup_ns=dict.fromkeys(bench.ARMS, 100))
        rng = random.Random(bench.SEED)
        rows = []
        for i in range(3):
            for arm in rng.sample(bench.ARMS, 2):
                counters = dict.fromkeys(bench.STEPS, 2*size+5 if arm == "baseline" else size+5)
                counters["view"] = size*2+6
                rows.append(dict(trial=i, arm=arm, rchar=counters, ns=dict.fromkeys(bench.STEPS, i+30),
                                 process=dict(Pss=45, fds=3, threads=1), output=[s*64 for s in "abc"]))
        end = dict(summary=bench.summarize(rows), final={})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"raw"
            def check(entries):
                path.write_text("".join(json.dumps(r)+"\n" for r in entries))
                return bench.audit(path, False)
            self.assertEqual(check([header,*rows,end]), end["summary"])
            idx = next(i for i,r in enumerate(rows) if r["arm"] == "candidate" and r["trial"])
            for altered in [dict(rchar=dict(rows[idx]["rchar"], more=2*size)),
                            dict(rchar=dict(rows[idx]["rchar"], last=size-1)),
                            dict(rchar=dict(rows[idx]["rchar"], view=size+17)),
                            dict(output=["f"*64]*3)]:
                with self.assertRaises(ValueError):
                    check([header,*rows[:idx],dict(rows[idx],**altered),*rows[idx+1:],end])
            for defect in ([header,*rows[1:],end], [header,*rows,end,end],
                           [dict(header, source="0"*64),*rows,end], [header,*rows,dict(end,summary={})]):
                with self.assertRaises(ValueError):
                    check(defect)

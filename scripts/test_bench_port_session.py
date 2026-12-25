"""Prevent incomplete, non-equivalent, or mistimed matched session claims."""
import json
from pathlib import Path
import tempfile
import unittest

import bench_port_session as port


class PairedSession(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"sample.jsonl"
        self.head = dict(schema=port.SCHEMA, samples=2, seed=port.SEED, system="Linux", machine="x86_64",
                         driver="a"*64, launcher="b"*64, fixture="c"*64, inputs="d"*64, started_ns=1,
                         storage="ram", expected=port.spec(),
                         tools={a:dict(revision=v*40,sha256=v*64,version="bh fixture",bytes=9)
                                for a,v in zip(port.ARMS,"ab")})
        self.end = dict(unchanged=True,finished_ns=4)
        self.rows = []
        tasks = {}
        for i,name,arm in port.sequence(2):
            new = (len(self.rows)+1).to_bytes(16,"big").hex()
            if name=="one":
                tasks[i,arm] = new
            task = tasks[i,arm] if name in ("review","export") else new
            fixed = port.oracle(name.startswith("context"))
            check = name=="check"
            result = dict(task=task,candidate=fixed["revisions"][-1],patch=fixed["patch"],
                          evidence=fixed["observations"][::2 if check else 1],
                          decisions=0 if check else (4 if name.endswith("reread") else 3),
                          checks=2 if check else 3,edits=1 if check else 2,eligible_us=1,elapsed_us=2)
            if name=="export":
                result = dict(task=task,publication="inert")
            payload = port.plan(name,task,Path("."),Path("."))[1]
            self.rows.append(dict(pair=i,workload=name,arm=arm,passed=True,exit=0,failure=None,
                                  outcome=result,counts={k:(i or 100) for k in port.MEASURES},
                                  watch_ns=110,input_bytes=len(payload),output_bytes=101))

    def audit(self):
        self.path.write_text("".join(json.dumps(x)+"\n" for x in (self.head,*self.rows,self.end)))
        return port.audit(self.path)[1]

    def case(self,name):
        return next(x for x in self.rows if x["workload"]==name and x["pair"]==1)

    def test_warmup_excluded_and_prerequisites_bound(self):
        stats = port.summary(self.audit())
        self.assertEqual(stats["one"]["clever"]["wall_ns"],dict(median=1.5,p95=2))
        self.case("review")["outcome"]["task"] = "f"*32
        self.assertRaises(ValueError,self.audit)

    def test_lost_record_and_revised_evidence(self):
        item = self.rows.pop(0)
        self.assertRaises(ValueError,self.audit)
        self.rows.insert(0,item)
        self.case("one")["outcome"]["evidence"][1] = "e"*64
        self.assertRaises(ValueError,self.audit)

    def test_mistimed_and_stale(self):
        self.end["unchanged"] = False
        self.assertRaises(ValueError,self.audit)
        self.end["unchanged"] = True
        self.case("context")["outcome"]["eligible_us"] = 3
        self.assertRaises(ValueError,self.audit)

    def test_failed_arm_suppresses_speed_claim(self):
        r = self.case("check")
        r.update(exit=1,passed=False,failure="command",outcome=None)
        self.assertEqual(port.summary(self.audit())["check"],dict(pairs=2,failures=1))
        r.update(passed=True)
        self.assertRaises(ValueError,self.audit)

    def test_wrong_budget_or_work(self):
        r = self.case("context_reread")
        r["outcome"]["decisions"] = 3
        self.assertRaises(ValueError,self.audit)
        r["outcome"]["decisions"] = 4
        r["counts"]["wall_ns"] = 0
        self.assertRaises(ValueError,self.audit)


if __name__=="__main__":
    unittest.main()

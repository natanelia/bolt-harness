"""Reject incomplete or mismatched port comparisons, including a lost warm-up."""
import json
from pathlib import Path
import tempfile
import unittest

import bench_ports as port


class PortAudit(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/"data.jsonl"
        self.headers = dict(schema=port.SCHEMA, seed=port.SEED, samples=2, machine="x86_64",
                            system="Linux", driver="f"*64, launcher="a"*64, fixture="e"*64, started_ns=2,
                            cases=port.inventory(), tools={
                                name:dict(revision=n*40,sha256=n*64,version="bh demo",bytes=30)
                                for name,n in zip(port.ARMS,"ab")})
        self.rows = [dict(pair=k, workload=name, arm=arm, exit=0, passed=True, watch_ns=3600,
                          failure=None, measurements={s: (k or 40) for s in port.MEASURES},
                          result=port.digest({"command":"version"}) if name=="version" else "e"*64,
                          revision=None if name=="version" else "f"*64)
                     for k,name,arm in port.sequence(2)]
        self.end = dict(finished_ns=8, unchanged=True)

    def audit(self):
        self.path.write_text("".join(json.dumps(x)+"\n" for x in [self.headers,*self.rows,self.end]))
        return port.audit(self.path)[1]

    def row(self,name="files"):
        return next(r for r in self.rows if r["workload"]==name)

    def test_equal_outputs_warmups_excluded(self):
        report = self.audit()
        for record in report.values():
            self.assertTrue(record["equivalent"])
            self.assertEqual(record["pairs"],2)
            self.assertEqual(record["clever"]["wall_ns"]["median"],1.5)
            self.assertEqual(record["rust"]["maxrss_kib"]["p95"],2)

    def test_incomplete_and_modified_case(self):
        first = self.rows.pop(0)
        self.assertRaises(ValueError,self.audit)
        self.rows += [first]
        self.assertRaises(ValueError,self.audit)
        self.rows.insert(0,self.rows.pop())
        self.headers["cases"] = [dict(v, size=v["size"]+1) for v in self.headers["cases"]]
        self.assertRaises(ValueError,self.audit)

    def test_invalid_measurement(self):
        self.row()["measurements"]["cpu_us"] = -1
        self.assertRaises(ValueError,self.audit)
        self.row()["measurements"]["cpu_us"] = 42
        self.end["unchanged"] = False
        self.assertRaises(ValueError,self.audit)

    def test_output_or_revision_mismatch(self):
        for field in ("revision","result"):
            row = self.row()
            original = row[field]
            row[field] = "9"*64
            report = self.audit()
            self.assertFalse(report["files"]["equivalent"])
            self.assertNotIn("wall_ns", report["files"]["clever"])
            self.assertTrue(report["version"]["equivalent"])
            row[field] = original

    def test_failures_cannot_disappear(self):
        row = self.row()
        row.update(exit=None,passed=False,failure="timeout",measurements=None,result=None,revision=None)
        report = self.audit()
        self.assertFalse(report["files"]["equivalent"])
        self.assertEqual(report["files"][row["arm"]]["failures"],1)
        row.update(passed=True)
        self.assertRaises(ValueError,self.audit)

    def test_invalid_timing(self):
        case = port.Case("files",Path(),[],[],0,0)
        body = json.dumps(dict(schema="bolt.event/1",seq=1,exit=0,event="terminal",status="answered",
                               result={"observed_us":-1,"recheck_us":11})).encode()
        self.assertRaisesRegex(ValueError,"timing",port.parse,case,body,"bh demo")


if __name__ == "__main__":
    unittest.main()

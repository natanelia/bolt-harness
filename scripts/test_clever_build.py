import json
from pathlib import Path
import tempfile
import unittest

from bench_clever_build import SCHEMA, LEAF, audit


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"build.jsonl"
        self.h = dict(schema=SCHEMA,leaf=LEAF,profile="dev",host="Linux",arch="x86_64",jobs=4,
                      edits=2,started_ns=30,driver="a"*64,revision="8"*40,archive="b"*64,
                      command=["make","-j4","CC=clang","CFLAGS=-O0","dev"])
        self.rows = [dict(phase=name,index=k,wall_ns=1000,cpu_us=1,max_child_rss_kib=10000,
                          code=0,executable_bytes=3,target_bytes=20,binary=str(k)*64,diagnostic=str(k)*64,
                          checker=str(k)*64,log="e"*64)
                     for name,k in [("initial",0),("unchanged",0),("edit",1),("edit",2)]]

    def audit(self):
        self.path.write_text("\n".join(json.dumps(x) for x in [self.h,*self.rows,{"finished_ns":40}]))
        return audit(self.path)

    def test_no_change_and_two_controller_edits(self):
        header,rows=self.audit()
        self.assertEqual(header,self.h)
        self.assertEqual(rows,self.rows)

    def test_stale_diagnostic_and_fingerprint(self):
        for key in ["binary","checker","diagnostic"]:
            original = self.rows[2][key]
            self.rows[2][key]=self.rows[0][key]
            with self.assertRaisesRegex(ValueError,"stale"):
                self.audit()
            self.rows[2][key]=original

    def test_failed_build_and_missing_rows(self):
        self.rows[2]["code"]=1
        self.assertRaises(ValueError,self.audit)
        self.rows.pop(2)
        self.assertRaises(ValueError,self.audit)

    def test_unreported_profile_change(self):
        self.h["command"][3] = "CFLAGS=-O3"
        self.assertRaises(ValueError,self.audit)

    def test_unidentified_overlay(self):
        self.h["rules"]=dict(revision="b"*40,files={"Makefile":"d"*64})
        self.assertRaisesRegex(ValueError,"overlay",self.audit)

    def test_bad_memory(self):
        self.rows[0]["target_bytes"] = 0
        self.assertRaises(ValueError,self.audit)


if __name__=="__main__":
    unittest.main()

"""Check the on-disk paired audit without a model."""
import copy
from hashlib import sha256
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import close as c


class Audit(unittest.TestCase):
    def setUp(self):
        self.header = dict(schema="bolt.close/1",driver=c.driver(),seed=c.SEED,cpus=c.CPUS,
                           model=c.session.MODEL,terminal=c.CONTROLLER,build=c.ARMS,
                           size=1117320768,before={"cpu":"cpu"},rounds=2)
        self.rows = [dict(arm=name,trial=i,unchanged=True,result=dict(
            removed=True,stopped=True,status=2 if name=="before" else 0,
            rss=c.TARGET,cancel=13000000,work=4000000000,terminal=3000000,close=30000000,prompt=3000000,
            active=dict(pss_kib=1650000, read_bytes=1123500000)))
            for i,order in c.schedule(2) for name in order]

    def check(self, rows):
        with tempfile.TemporaryDirectory() as t:
            f=Path(t)/"observations.jsonl"
            body=b"".join(c.encode(row) for row in [self.header,*rows])
            f.write_bytes(body+c.encode(dict(after=dict(cpu="cpu"),sha256=sha256(body).hexdigest())))
            return c.audit(f)

    def test_honest_failure_count(self):
        report=self.check(self.rows)
        self.assertEqual(report["before"]["unclean"],2)
        self.assertEqual(report["after"]["unclean"],0)
        self.assertEqual(report["after"]["cancel_ms"],[13]*3)

    def test_no_unpaired_or_lost_exit(self):
        for key,value in (("removed", False),("stopped",False),("rss",c.TARGET-1),
                          ("close",1),("status",True),("cancel",0),("work",-1)):
            changed=copy.deepcopy(self.rows)
            changed[1]["result"][key]=value
            with self.subTest(key=key),self.assertRaises(AssertionError):
                self.check(changed)
        for fixture in (self.rows[:-1],self.rows+list(self.rows),list(reversed(self.rows))):
            with self.assertRaises((AssertionError,StopIteration)):
                self.check(fixture)


if __name__ == "__main__":
    unittest.main()

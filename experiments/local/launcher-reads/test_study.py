"""Synthetic controls for the launch comparison. Never consult held-out answers here."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study
from bench_port_session import digest


class Tests(unittest.TestCase):
    def setUp(self):
        self.case = deepcopy(study.PROBE)
        self.case["files"]["label.ts"] = "const meta = 0;\r\n" + self.case["files"]["label.ts"]
        self.case["line"] = 2
        start = study.revision(self.case["files"], False)
        data = self.case["files"]["label.ts"].encode()
        i = data.index(b"export")
        ref = dict(path="label.ts", line=2, revision=start, to=len(data)-1, content=digest(b"bolt.span/1", data[i:-1]))
        ref["from"] = i
        self.good = dict(base=start, scope=study.scope(self.case, False), candidate=None, unchanged=True,
                         host_changes=False, patch_bytes=0, unresolved=0, answer=study.sha(b"Grey"),
                         refs=[ref], status="answered", exit=0)

    def test_grade(self):
        self.assertTrue(study.grade(self.good, self.case)["delivered"])
        for key, other in dict(answer=study.sha(b"Gray"), scope=[], candidate="a", unchanged=False, host_changes=True,
                               patch_bytes=1, unresolved=1, refs=[], status="blocked", exit=1, base="a").items():
            self.assertFalse(study.grade({**self.good, key: other}, self.case)["delivered"], key)

    def test_refs(self):
        for key, other in {"path": "other.ts", "content": "x", "line": 1, "to": 9, "from": 3, "revision": ""}.items():
            row = deepcopy(self.good)
            row["refs"][0][key] = other
            self.assertFalse(study.grade(row, self.case)["delivered"], key)

    def test_order(self):
        order = study.schedule()
        self.assertEqual(len(set(order)), 16)
        self.assertEqual(sum(label == "permissions" for _, label in order[::2]), 4)
        self.assertEqual([n for n, _ in order[::2]], [n for n, _ in order[1::2]])


if __name__ == "__main__":
    unittest.main()

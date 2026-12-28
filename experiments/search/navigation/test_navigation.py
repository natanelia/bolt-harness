"""Test omission, provenance and wrong-answer handling without invoking any executables."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import navigation as n

SCOPE, MEMBER = "a"*64, "b"*64


class Recording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {"cpu":"example", "memory_events":"oom 0"}
        cls.sample = [
            dict(schema=n.SCHEMA, seed=n.SEED, drivers=n.digests(), fixture=n.chat.fixture(n.KIB,n.COUNT),
                 tree="f"*64, revision=SCOPE, member=MEMBER, rounds=1, before=env,
                 host=dict(arch="x86_64", cpus=[0]),
                 builds={k:dict(checkpoint=True, tools={}, revision=v, schema="bolt.build/1")
                         for k,v in n.SOURCES.items()},
                 binary={k:dict(sha256=v) for k,v in n.EXPECTED.items()},
                 ready_ns={arm:1 for arm in n.ORDER if arm!="rg4"})]
        for i, order in n.plan(1):
            values = {}
            for arm in order:
                values[arm] = dict(ns=[1,2,3], output=n.signatures(arm, SCOPE, MEMBER, n.terms()))
                if arm in n.ARMS:
                    sides = 1 if arm.startswith("after") else 2
                    values[arm].update(cpu=[3,2,1], reads=[2*n.SIZE,2*n.VOLUME,sides*n.SIZE],
                                       process=dict(Pss=1, Rss=3, fds=4, threads=3))
            cls.sample.append(dict(values=values, order=order, trial=i))
        cls.sample.append(dict(tree="f"*64, revision=SCOPE, member=MEMBER, after=env))

    def audit(self, rows):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"test.jsonl"
            path.write_bytes(b"".join(n.wire(row) for row in rows))
            return n.audit(path)

    def test_complete(self):
        self.assertEqual(set(self.audit(self.sample)), set(n.ORDER))

    def test_incomplete(self):
        for data in (self.sample[:2], self.sample[1:], self.sample[:-1], self.sample+[None]):
            with self.assertRaises(ValueError):
                self.audit(data)

    def test_disagreement(self):
        for path, value in [
            ((0,"revision"), MEMBER),
            ((0,"binary","after","sha256"), n.EXPECTED["before"]),
            ((0,"builds","before","revision"), n.SOURCES["after"]),
            ((0,"drivers","navigation"), "0"*64),
            ((1,"values","codex4","output",1), MEMBER),
            ((2,"values","rg4","output",0), SCOPE),
            ((2,"values","before-parallel","ns",2), True),
            ((2,"values","after-parallel","reads",2), 0),
            ((2,"values","after","reads",2), 2*n.SIZE),
            ((2,"values","before","reads",0), n.SIZE),
            ((3,"tree"), "e"*64),
            ((3,"member"), "e"*64),
            ((0,"schema"), "bolt.navigation/1"),
        ]:
            doc = loc = copy.deepcopy(self.sample)
            for key in path[:-1]:
                loc = loc[key]
            loc[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.audit(doc)


if __name__ == "__main__":
    unittest.main()

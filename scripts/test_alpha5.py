"""Corruption, transport and target controls for the release workflows. No guest or model."""
import base64
from copy import deepcopy
import io
import json
from types import SimpleNamespace
import unittest

from capture_ir import compatible_triple
from check_alpha5 import LAB, audit, check_attached, check_models, check_pairs, context, read
from compare_codex import assemble, pipelined
from index_ir import index
from package import sha
from package_ir import check_manifest


class RecordedTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = context()
        cls.trials = read(LAB/"files.jsonl")
        cls.client = json.loads((LAB/"attached.json").read_bytes())

    def test_complete(self):
        result = audit(self.trials,self.ctx)
        self.assertEqual(result["reads"]["codex"]["wall_ns"]["n"],100)
        check_attached(self.client,self.ctx)

    def test_wrong_sample(self):
        rows = self.trials
        for case,arm,field,value in (
            ("reads","bolt","pages",2), ("large","bolt","process_ns",1),
            ("reads","codex","sha256","0"*64), ("reads","codex","requests",1),
            ("large","previous","references",1), ("search","bolt","inline",False),
            ("large","bolt","checker","0"*64), ("reads","bolt","base","0"*64),
            ("search","bolt","ref",{}), ("reads","previous","pss_kib",None),
            ("search","bolt","task",rows[1]["task"]),
        ):
            with self.subTest(case=case,arm=arm,field=field):
                bad = list(rows)
                i = next(i for i,r in enumerate(rows) if r.get("name")==case and
                         r["arm"]==arm and r["trial"]==20)
                bad[i] = {**rows[i],field:value}
                with self.assertRaises(ValueError):
                    audit(bad,self.ctx)

    def test_schedule(self):
        rows = self.trials
        for items in (rows[:1]+rows[2:], rows[:1]+[rows[2],rows[1]]+rows[3:],
                      rows[:-1]+rows[-2:], [{**rows[0],"source":{}}]+rows[1:]):
            with self.assertRaises(ValueError):
                audit(items,self.ctx)

    def test_model_checks(self):
        check_models()

    def test_paired_transport(self):
        rows = read(LAB/"attached-pairs.jsonl")
        check_pairs(rows,self.ctx)
        bad = deepcopy(rows[1])
        bad["native"]["reads"]["requests"] = 1
        with self.assertRaises(ValueError):
            check_pairs([rows[0],bad,*rows[2:]],self.ctx)
        with self.assertRaises(ValueError):
            check_pairs(rows[:-2]+rows[-1:],self.ctx)
        sample = deepcopy(rows[1])
        sample["helpers"] = [dict(name="bh",exit=-9)]
        with self.assertRaises(ValueError):
            check_pairs([rows[0],sample,*rows[2:-1],{**rows[-1],"abnormal_exit_trials":[]}],self.ctx)

    def test_missing_reference(self):
        bad = deepcopy(self.client)
        bad["references"][-1]["to"] -= 1
        with self.assertRaises(ValueError):
            check_attached(bad,self.ctx)


class Transport(unittest.TestCase):
    def setUp(self):
        self.sources = {"a":"éx".encode(),"b":b""}
        def frame(i,items):
            return dict(event="observation",op="inspect",base="r0",
                        result=dict(part=i,bytes=3,more=i==0,files=items))
        self.frames = [
            frame(0,[dict(span="s1",path="a",offset=0,bytes=3,text="é")]),
            frame(1,[dict(span="s1",path="a",offset=2,bytes=3,text="x"),
                     dict(span="s2",path="b",offset=0,bytes=0,text="")])
        ]

    def test_pages(self):
        self.assertEqual(assemble(self.frames,self.sources,3),("éx".encode(),["s1","s2"]))
        for case in (self.frames[:1], self.frames[::-1], self.frames+[self.frames[0]]):
            with self.assertRaises(ValueError):
                assemble(case,self.sources,3)

    def test_malformed_parts(self):
        for key,bad in (("span","s2"),("path","b"),("offset",1),("bytes",4),("text","")):
            frames = deepcopy(self.frames)
            frames[-1]["result"]["files"][0][key] = bad
            with self.assertRaises(ValueError):
                assemble(frames,self.sources,3)

    def test_pipeline(self):
        def simulate(ids):
            lines = [dict(id=i,result={"dataBase64":base64.b64encode(str(i).encode()).decode()}) for i in ids]
            raw = "".join(json.dumps(x)+"\n" for x in lines).encode()
            p = SimpleNamespace(stdin=io.BytesIO(),stdout=io.BytesIO(raw),args=["codex"])
            return pipelined(SimpleNamespace(p=p,seq=0,paths=dict(a="A",b="B")),["a","b"])
        self.assertEqual(simulate([2,1]),dict(a=b"1",b=b"2"))
        for ids in ([1,1],[2,3],[1]):
            with self.assertRaises(ValueError):
                simulate(ids)


class ModuleChecks(unittest.TestCase):
    def test_apple_versions(self):
        app = "arm64-apple-macosx13.0.0"
        target = "aarch64-apple-darwin"
        self.assertTrue(compatible_triple(target,app,app))
        self.assertTrue(compatible_triple(target,app,"arm64-apple-macosx11.0.0"))
        for triple in ("arm64-apple-macosx14.0.0","arm64-apple-macosx13.0.1",
                       "x86_64-apple-macosx13.0.0","arm64-apple-macosx10.9.0",
                       "arm64-apple-ios13.0.0","arm64-apple-macosx13.0.0-extra"):
            self.assertFalse(compatible_triple(target,app,triple))
        self.assertFalse(compatible_triple(target,"arm64-apple-macosx11.0.0",app))

    def test_targets(self):
        t = "aarch64-pc-windows-gnu"
        self.assertTrue(compatible_triple(t+"llvm",t,t))
        self.assertFalse(compatible_triple(t+"llvm",t,t+"llvm"))
        linux = "x86_64-unknown-linux-musl"
        self.assertFalse(compatible_triple(linux,t,t))

    def test_index(self):
        raw = b"; decoded\n; Function Attrs: nounwind\ndefine internal void @a() {\n  ret void\n}\n"
        table = index(io.BytesIO(raw),1).decode().splitlines()[1].split("\t")
        self.assertEqual(table[:2],["3","5"])
        offset,size = map(int,table[2:4])
        self.assertEqual(raw[offset:offset+size],b"define internal void @a() {\n  ret void\n}\n")
        self.assertEqual(table[-2:],["decoded","a"])
        for data in (raw[:-2],raw*2,b"declare i32 @f()\n"):
            with self.assertRaises(ValueError):
                index(io.BytesIO(data))

    def test_mismatched_record(self):
        header,*rows = read(LAB/"platforms/builds.jsonl")
        b = rows[0]
        original = (LAB/"ir/linux-x86_64.json").read_bytes()
        check_manifest(header,b,original)
        with self.assertRaises(ValueError):
            check_manifest(header,{**b,"sha256":"0"*64},original)
        for k,v in (("verified",False),("target","x86_64-pc-windows-gnu"),("path","../escape.ll")):
            manifest = json.loads(original)
            manifest["modules"][0][k] = v
            raw = json.dumps(manifest).encode()
            edited = deepcopy(b)
            edited["llvm_ir"]["manifest_sha256"] = sha(raw)
            with self.assertRaises(ValueError):
                check_manifest(header,edited,raw)


if __name__ == "__main__":
    unittest.main()

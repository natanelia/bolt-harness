"""Offline oracles and negative controls for the tree-search comparison."""
from copy import deepcopy
import json
import random
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_reader
import bench_tree as tree


class SearchTrials(unittest.TestCase):
    def test_reference_locations_cover_the_whole_tree_and_exclude_the_last_literal(self):
        for n, width in [(8, 96), (129, 512), (69, 65536)]:
            with self.subTest(files=n), TemporaryDirectory() as tmp:
                root = Path(tmp)
                expected = tree.build(root, n, width)
                self.assertEqual(audit_reader.tree_matches(n,False), list(map(list, expected)))
                contents = {p.relative_to(root).as_posix(): p.read_bytes()
                            for p in root.rglob("*") if p.is_file()}
                self.assertEqual(n, len(contents))
                self.assertTrue(all(len(data) == width for data in contents.values()))
                actual = []
                for name, data in contents.items():
                    for q in tree.QUERIES:
                        offset = data.find(q.encode())
                        if offset != -1:
                            self.assertEqual(1, data.count(q.encode()))
                            actual.append((q, name, 1+data[:offset].count(b"\n"), offset))
                self.assertEqual(sorted(actual), expected)
                self.assertEqual(tuple(row[0] for row in expected), tree.QUERIES[:-1])
                encoded = "\n".join(f"./{path}:{line}:{pos}:{q}"
                                    for q, path, line, pos in reversed(expected))
                self.assertEqual(tree.read_rg(encoded), expected)
                self.assertNotEqual(tree.read_rg(encoded.replace(":2:", ":1:")), expected)
                self.assertNotEqual(tree.read_rg(encoded+"\n"+encoded), expected)
                before = tree.fingerprint(root)
                (root/"added.py").write_bytes(b"")
                self.assertNotEqual(tree.fingerprint(root), before)

    def test_audit_requires_all_locations_and_recomputes_rank_and_order(self):
        arms = ["bolt","control"]
        source = "e"*64
        hits = audit_reader.tree_matches(512,True)
        with TemporaryDirectory() as tmp:
            self.assertEqual(hits, list(map(list, tree.build(Path(tmp),512,128,True))))
            log = Path(tmp)/"trial.jsonl"
            header = dict(schema="bolt.tree-search/2", files=512, selected=16, width=128, cycles=2,
                          seed=tree.SEED, queries=list(tree.QUERIES), globs=["focus_*"], arms=arms,
                          source=source, script="a"*64, expected=hits, workers={}, codex_ready_ns=None,
                          binaries={a:dict(sha256="0"*64) for a in arms}, wait4=True,launcher="f"*64)
            rows = [header]
            order = random.Random(tree.SEED)
            for trial in range(3):
                for arm in order.sample(arms,len(arms)):
                    rows.append(dict(arm=arm, locations=deepcopy(hits), revision="1"*64, trial=trial,
                                     observed_us=2,recheck_us=1,minor_faults=1,voluntary_switches=2,
                                     forced_switches=0,wall_ns=[10000,5000,6000][trial],cpu_us=4,maxrss_kib=7))
            rows.append(dict(summary={a:dict(n=2,p50=5000,p95=6000) for a in arms},end={},source=source))

            def audit(data):
                log.write_text("".join(json.dumps(x)+"\n" for x in data))
                return audit_reader.audit(log)

            self.assertEqual(audit(rows),rows[-1]["summary"])
            for i,key,value in [
                    (0,"expected",hits[:-1]),(1,"locations",hits[1:]),
                    (3,"revision","b"*64),(4,"maxrss_kib",0),(2,"arm",rows[1]["arm"]),
                    (4,"recheck_us",9),(-1,"source","a"*64),(-1,"summary",{})]:
                copy = deepcopy(rows)
                copy[i][key] = value
                with self.subTest(field=key), self.assertRaises(ValueError):
                    audit(copy)
            with self.assertRaises(ValueError):
                audit(rows[:-1])
            with self.assertRaises(ValueError):
                audit(rows+[rows[-1]])

    def test_read_only_linux_command_is_fixed(self):
        for jobs in [1, 4]:
            cmd = tree.rg_args("/bin/rg", jobs)
            self.assertEqual(cmd[0], "/bin/rg")
            self.assertEqual(cmd[-2:], ["--", "."])
            self.assertEqual(cmd[cmd.index("-j")+1], str(jobs))
            self.assertEqual(cmd.count("-e"), len(tree.QUERIES))

    def test_filtered_arms_exclude_a_real_hit_outside_the_declared_set(self):
        with TemporaryDirectory() as tmp:
            project=Path(tmp)
            expected=tree.build(project,256,512,True)
            self.assertEqual(len(expected),7)
            allowed=list(project.rglob(tree.FILTER))
            self.assertEqual(len(allowed),8)
            self.assertEqual(sum(tree.QUERIES[-1] in f.read_text() for f in allowed), 0)
            self.assertEqual(sum(tree.QUERIES[-1] in f.read_text()
                                 for f in project.rglob("*") if f.is_file()),1)
            cmd=tree.rg_args("/bin/rg",4,True)
            self.assertEqual(cmd[cmd.index("--glob")+1],tree.FILTER)
            self.assertEqual(sorted(q for q,_,_,_ in expected),list(tree.QUERIES[:-1]))

    def test_incomplete_scan_data_cannot_be_timed_as_success(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = dict(files=10, bytes=5120, omitted=0, host_changes=False, model_calls=0,
                          view="live, rechecked", revision="a"*64, observed_us=2, recheck_us=1,
                          results=[dict(query=q, truncated=False, matches=0, hits=[]) for q in tree.QUERIES])
            event = dict(event="terminal", status="answered", result=result)
            def run(data):
                with patch.object(tree, "native", return_value=(data, 2500)):
                    tree.bolt(None, root, {}, 10, 512, root/"state")
            encoded = json.dumps(event)
            run(encoded)
            with patch.object(tree, "native", return_value=(encoded, 2500)):
                with self.assertRaises(ValueError):
                    tree.bolt(None, root, {}, 10, 512, root/"state", 4)
            result["queued_file_reads"] = 20
            with patch.object(tree, "native", return_value=(json.dumps(event), 2500)) as call:
                _, stats = tree.bolt(None, root, {}, 10, 512, root/"state", 4)
                self.assertEqual(stats["queued_file_reads"], 20)
                self.assertIn("--workers", call.call_args.args[1])
            for bad in [encoded+"\n"+encoded, encoded.replace('"matches": 0', '"matches": 1'),
                        encoded.replace("answered", "partial"),
                        encoded.replace('"truncated": false', '"truncated": true'),
                        encoded.replace('"omitted": 0', '"omitted": 2')]:
                with self.assertRaises(ValueError):
                    run(bad)


if __name__ == "__main__":
    unittest.main()

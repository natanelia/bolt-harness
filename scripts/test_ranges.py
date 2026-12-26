"""Paired read benchmarks require exact byte equality, coverage and stable revisions."""
import json
import random
import tempfile
import unittest
from pathlib import Path

import bench_ranges as bench


class ReadBenchmark(unittest.TestCase):
    def test_one_sed_invocation_and_independent_reference_agree(self):
        import subprocess
        for kib in (2, 8, 128):
            with self.subTest(kib=kib):
                ranges = bench.selections(kib)
                self.assertEqual(ranges[0][0], 1)
                self.assertEqual(ranges[-1][1]*bench.WIDTH, kib*1024)
                self.assertTrue(all(a[1]<b[0] for a,b in zip(ranges,ranges[1:])))
                text = "".join(bench.source(i) for i in range(1,ranges[-1][1]+1))
                self.assertEqual(len(text), kib*1024)
                command = ["sed", "-n", *[v for a,b in ranges for v in ("-e",f"{a},{b}p")]]
                result = subprocess.run(command, input=text, capture_output=True, text=True, check=True)
                self.assertEqual(len(result.stdout), 2048)
                self.assertEqual(result.stdout, bench.reference(ranges))

    def test_missing_and_changed_read_results_are_not_samples(self):
        arms = ["bolt","sed","serial"]
        ranges = bench.selections(2)
        digest = bench.hashlib.sha256(bench.reference(ranges).encode()).hexdigest()
        head = dict(schema="bolt.ranges/1", seed=bench.SEED, arms=arms, cycles=2, kib=2,
                    path=bench.FILE, lines=ranges, output_bytes=2048, source=digest, output=digest,
                    codex_ready_ns=None, binaries=dict(bolt=dict(sha256="a"*64),sed=dict(sha256="b"*64)),
                    command=["/bin/sed","-n", *[v for a,b in ranges for v in ("-e", f"{a},{b}p")],
                             "--",bench.FILE])
        reorder = random.Random(bench.SEED)
        rows = [dict(trial=i,arm=k,ns=i+1,calls=8 if k=="serial" else 1,revision="c"*64,
                     observed_us=0,recheck_us=0)
                for i in range(3) for k in reorder.sample(arms,3)]
        last = dict(summary={k:bench.distribution([2,3]) for k in arms},final={})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"data"
            def check(contents):
                path.write_text("".join(json.dumps(e)+"\n" for e in contents))
                return bench.audit(path,verbose=False)

            self.assertEqual(check([head,*rows,last]), last["summary"])
            alternate = [dict(row,revision="d"*64) if row["arm"]=="serial" else row for row in rows]
            for data in ([head,*rows[1:],last], [head,*alternate,last],
                         [head,*rows,last,last], [dict(head,source="e"*64),*rows,last],
                         [head,*rows,dict(last,summary={})]):
                with self.assertRaises(ValueError):
                    check(data)

    def test_resource_comparison_requires_all_child_counters(self):
        arms = ["bolt", "control"]
        ranges = bench.selections(2)
        text = bench.reference(ranges).encode()
        data = "".join(bench.source(n) for n in range(1, 33)).encode()
        h = dict(schema="bolt.ranges/1", seed=bench.SEED, arms=arms, cycles=2, kib=2,
                 path=bench.FILE, lines=ranges, output_bytes=len(text), command=None,
                 source=bench.hashlib.sha256(data).hexdigest(), output=bench.hashlib.sha256(text).hexdigest(),
                 codex_ready_ns=None, binaries={a:dict(sha256="c"*64) for a in arms},
                 driver=dict(source="e"*64,executable="f"*64,wait4=True))
        rng = random.Random(bench.SEED)
        rows = [dict(trial=i, arm=k, ns=i+1, calls=1, revision="d"*64,
                     observed_us=0, recheck_us=0, maxrss_kib=30, cpu_us=700,
                     minor_faults=8, voluntary_switches=2, forced_switches=0)
                for i in range(3) for k in rng.sample(arms, 2)]
        last = dict(summary={k:bench.distribution([2,3]) for k in arms},final={})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"data"
            def check(contents):
                path.write_text("".join(json.dumps(e)+"\n" for e in contents))
                return bench.audit(path,verbose=False)
            self.assertEqual(check([h,*rows,last]), last["summary"])
            for defect in [dict(maxrss_kib=0), dict(cpu_us=-1), dict(forced_switches=-1),
                           dict(calls=0), dict(revision="e"*64)]:
                with self.assertRaises(ValueError):
                    check([h,*rows[:-1],dict(rows[-1],**defect),last])
            with self.assertRaises(ValueError):
                check([dict(h,driver=dict(h["driver"],wait4=False)),*rows,last])

    def test_large_file_versions_are_frozen_independently(self):
        arms = ["bolt", "control"]
        ranges = bench.selections(1024)
        text = bench.reference(ranges).encode()
        source = bench.hashlib.sha256()
        for n in range(1, 1024 * 1024 // bench.WIDTH + 1):
            source.update(bench.source(n).encode())
        pins = dict(bolt="a"*64, control="b"*64)
        head = dict(schema="bolt.ranges/2", seed=bench.SEED, arms=arms, cycles=2, kib=1024,
                    path=bench.FILE, lines=ranges, output_bytes=len(text), command=None,
                    source=source.hexdigest(), output=bench.hashlib.sha256(text).hexdigest(),
                    codex_ready_ns=None, binaries={a:dict(sha256="c"*64) for a in arms},
                    driver=dict(source="e"*64, executable="f"*64, wait4=True), live_upgrade=pins)
        rng = random.Random(bench.SEED)
        rows = [dict(trial=i, arm=k, ns=i+1, calls=1, revision=pins[k],
                     observed_us=0, recheck_us=0, maxrss_kib=30, cpu_us=700,
                     minor_faults=8, voluntary_switches=2, forced_switches=0)
                for i in range(3) for k in rng.sample(arms, 2)]
        last = dict(summary={k:bench.distribution([2, 3]) for k in arms}, final={})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"data"

            def check(h, samples):
                path.write_text("".join(json.dumps(e)+"\n" for e in [h, *samples, last]))
                return bench.audit(path, verbose=False)

            self.assertEqual(check(head, rows), last["summary"])
            for patch in [dict(schema="bolt.ranges/1"), dict(live_upgrade=None),
                          dict(live_upgrade=dict(control=pins["control"])),
                          dict(live_upgrade=dict(pins, bolt=pins["control"])),
                          dict(live_upgrade=dict(pins, control="?"*64)),
                          dict(live_upgrade=dict(pins, bolt="1"*64)), dict(cycles=0), dict(cycles=1),
                          dict(output="a"*64), dict(kib=1023)]:
                with self.subTest(patch=patch), self.assertRaises(ValueError):
                    check(dict(head, **patch), rows)
            for samples in (rows[:-1], [*rows, rows[0]], [{}, *rows[1:]]):
                with self.assertRaises(ValueError):
                    check(head, samples)
            for broken in (b"", b"{", b" "*65536+b"{}\n"):
                path.write_bytes(broken)
                with self.assertRaises(ValueError):
                    bench.audit(path, verbose=False)
            for index, row in enumerate(rows):
                other = next(p for p in pins.values() if p != row["revision"])
                for defect in [dict(revision=other), dict(revision="e"*64), dict(maxrss_kib=0),
                               dict(recheck_us=False), dict(ns=True)]:
                    changed = rows.copy()
                    changed[index] = dict(row, **defect)
                    with self.subTest(index=index, defect=defect), self.assertRaises(ValueError):
                        check(head, changed)

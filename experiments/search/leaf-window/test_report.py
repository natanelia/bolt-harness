#!/usr/bin/env python3
"""Synthetic replay only. Run from Bolt's source root with Python 3.11+."""
from copy import deepcopy
import json
from pathlib import Path
from hashlib import sha256
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report as r
from report import pair as p, reader as a


def fixture():
    n, count, rev = 4, 8192, "a" * 64
    ids = dict(candidate="b" * 64, control=p.CONTROL)
    checks = dict(schema="bolt.directory-pair-checks/1", binary=ids, files=2050,
                  cases={k: v for v, names in r.CASES.items() for k in names.split()},
                  driver=p.digest(HERE / "check_leaf_window.py"), affinity=[2, 3],
                  host="Linux x86-64", provider=False)
    bins = {k: dict(sha256=v, version=p.VERSION, path_alias_warning=False) for k, v in ids.items()}
    params = dict(files=count, cycles=n, arch="x86_64", affinity=[2, 3], kernel="test", quota="2", cpu="test")
    h = dict(**params, schema=p.SCHEMA, seed=p.SEED, kib=4096, fixture=p.warm.fixture(4096, count),
             drivers=p.drivers(), reference=p.oracle.expected(count, rev), binaries=bins,
             ready_ns={k: 1 for k in bins}, before=dict(time_ns=1))
    _, body = p.parse_header(h)
    rows = []
    # Four real pairs have wall ratios 2.0, 0.5, 1.0 and 0.75. The warm-up is an outlier.
    control = [400, 100, 300, 300, 400]
    candidate = [99999, 200, 150, 300, 300]
    for trial, mode, arm in p.schedule(n):
        ns = 1000 * (control if arm == "control" else candidate)[trial]
        if mode == "terminal":
            sample = dict(ns=ns, calls_ns=[ns], reads=[8388608], revision=rev[:12], output=body,
                          process={k: 1 for k in p.MEMORY})
        else:
            sample = {k: 0 for k in p.TIMES}
            sample.update(revision=rev, wall_ns=ns, cpu_us=10, user_us=9, system_us=1,
                          recheck_us=30, observed_us=20)
        rows.append(dict(trial=trial, arm=arm, mode=mode, sample=sample))
    end = dict(complete=True, after=dict(time_ns=2), fixture=h["fixture"], revision=rev,
               summary=p.series(h, rows), sha256=sha256(b"".join(map(p.canonical, [h, *rows]))).hexdigest())
    seed = 62457
    hits = a.tree_matches(count, False, True)
    th = dict(**params, schema="bolt.tree-search/3", seed=seed, width=512,
              queries=[f"answer_cost_{i:02}" for i in range(8)], expected=hits, globs=[],
              source=rev, selected=count, layout="flat", wait4=True,
              script=h["drivers"]["bench_tree.py"], launcher=p.digest(p.ROOT / "scripts/measure_child.cpp"),
              binaries=dict(control=bins["control"], bolt=bins["candidate"]), workers={},
              arms=["bolt", "control"], codex_ready_ns=None, start=dict(time_ns=1))
    rng, trows = random.Random(seed), []
    for i in range(n + 1):
        for arm in rng.sample(th["arms"], 2):
            trows.append(dict(trial=i, arm=arm, revision=rev, locations=hits, observed_us=20, recheck_us=30,
                              wall_ns=1000 * (control if arm == "control" else candidate)[i],
                              cpu_us=20 if arm == "control" else 30, maxrss_kib=123, minor_faults=2,
                              voluntary_switches=5 if arm == "bolt" else 0, forced_switches=0))
    last = dict(source=rev, end=dict(time_ns=2),
                summary={k: a.percentiles(v * 1000 for v in seq[1:])
                         for k, seq in (("control", control), ("bolt", candidate))})
    return checks, [h, *rows, end], [th, *trows, last]


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples = fixture()

    def setUp(self):
        self.g, self.d, self.t = deepcopy(self.samples)

    def read(self, **kwargs):
        with tempfile.TemporaryDirectory(dir=HERE) as top:
            paths = [Path(top) / name for name in ("checks", "groups", "counters")]
            for path, data in zip(paths, ([self.g], self.d, self.t), strict=True):
                path.write_bytes(b"".join(map(p.canonical, data)))
            with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
                return r.report(*paths, **kwargs)

    def test_order_and_ratios(self):
        result = self.read()
        for mode in ("fresh", "terminal", "wait4"):
            s = result[mode]
            self.assertEqual(s["faster"], 2)
            wall = s["metrics"]["wall_ns"]
            self.assertEqual(wall["paired_ratio_ppm"],
                             dict(n=4, p10=500000, p50=750000, p90=2000000, p95=2000000))
            self.assertEqual(wall["delta"]["p50"], -100000)
            self.assertEqual(wall["candidate"]["p95"], 300000)
        self.assertEqual(result["fresh"]["wall_ratio_ppm_by_first"]["candidate"]["n"], 2)
        wait = result["wait4"]["metrics"]
        self.assertEqual(wait["cpu_us"]["paired_ratio_ppm"]["p50"], 1500000)
        self.assertEqual(wait["voluntary_switches"]["delta"]["p50"], 5)
        self.assertNotIn("paired_ratio_ppm", wait["voluntary_switches"])
        self.assertEqual(wait["outside_passes_ns"]["control"]["p50"], 250000)

    def test_change_negative_control(self):
        self.g["cases"]["changed_mode"] = "answered"
        with self.assertRaises(ValueError):
            self.read()

    def test_wrong_pin(self):
        with self.assertRaises(ValueError):
            self.read(candidate_sha256="d" * 64)

    def test_other_binary(self):
        self.t[0]["binaries"]["bolt"] = {**self.t[0]["binaries"]["bolt"], "sha256": "c" * 64}
        with self.assertRaises(ValueError):
            self.read()

    def test_unmatched_placement(self):
        self.t[0]["affinity"] = [1, 2]
        with self.assertRaises(ValueError):
            self.read()

    def test_reordered_pairs(self):
        self.t[3], self.t[4] = self.t[4], self.t[3]
        with self.assertRaises(ValueError):
            self.read()

    def test_changed_command_time(self):
        self.d[5]["sample"]["ns"] = 23
        with self.assertRaises(ValueError):
            self.read()

    def test_missing_waited_child(self):
        self.t[2]["cpu_us"] = 0
        with self.assertRaises(ValueError):
            self.read()


if __name__ == "__main__":
    unittest.main()

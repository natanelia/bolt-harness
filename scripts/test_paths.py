"""A truncated first page, missing match or stale revision is never a faster answer."""
import contextlib
import fnmatch
import io
import json
from pathlib import Path
import random
import tempfile
import unittest

import bench_paths as bench


class PathBenchmark(unittest.TestCase):
    def test_filter_and_coverage(self):
        for count, matches in [(1, 0), (3, 3), (128, 32), (8192, 64), (8192, 256)]:
            paths = list(bench.names(count, matches))
            self.assertEqual(len(set(p for p, _ in paths)), count)
            found = [p for p, _ in paths if fnmatch.fnmatchcase(Path(p).name, bench.GLOB)]
            self.assertEqual(found, [p for p, selected in paths if selected])
            self.assertEqual(len(found), matches)
        for counts in ((0, 0), (128, -1), (64, 65), (500, 257)):
            with self.assertRaises(ValueError):
                list(bench.names(*counts))

    def test_full_output_and_page_charges(self):
        arms = ["bolt", "rg", "codex"]
        digest = bench.hashed(sorted(s for s, hit in bench.names(128, 65) if hit))
        h = dict(schema="bolt.path-lab/1", seed=bench.SEED, arms=arms, cycles=2, files=128,
                 matches=65, page=64, output=digest, binaries={a:{} for a in arms}, codex_ready_ns=12)
        order = random.Random(bench.SEED)
        rows = [dict(trial=i, arm=a, output=digest, calls=2 if a=="bolt" else 1, ns=i+1,
                     revision="1"*64, observed_us=0, recheck_us=0)
                for i in range(3) for a in order.sample(arms, len(arms))]
        end = dict(summary={a:bench.distribution([2, 3]) for a in arms}, final={})
        index = next(i for i,r in enumerate(rows) if r["trial"] and r["arm"] == "bolt")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            path = Path(tmp)/"data"
            def check(contents):
                path.write_text("".join(json.dumps(r)+"\n" for r in contents))
                return bench.audit(path)
            self.assertEqual(check([h, *rows, end]), end["summary"])
            for change in (dict(revision="2"*64), dict(calls=1), dict(ns=0), dict(output="3"*64)):
                with self.assertRaises(ValueError):
                    check([h, *rows[:index], dict(rows[index], **change), *rows[index+1:], end])
            for data in ([h, *rows[1:], end], [dict(h, matches=64), *rows, end],
                         [dict(h, page=256), *rows, end], [dict(h, control_page=64), *rows, end],
                         [h, *rows, end, end], [h, *rows, dict(end, summary={})]):
                with self.assertRaises(ValueError):
                    check(data)

"""Check individual launches and the paired history experiment, without running any CLI."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import bench_history_candidates as cursor
import bench_session_window as window

DATA = Path(__file__).resolve().parents[1] / "evidence/development/terminal/session-window"
OPTS = SimpleNamespace(sessions=10000, cycles=100, candidate=None, control=None)


class HistoryPairs(unittest.TestCase):
    def controls(self, report, audit, mutations):
        with contextlib.redirect_stdout(io.StringIO()):
            audit(report, OPTS)
            for i, mutate in enumerate(mutations):
                with self.subTest(i=i):
                    r = deepcopy(report)
                    mutate(r)
                    with self.assertRaises(ValueError):
                        audit(r, OPTS)

    def test_session_window(self):
        data = window.read_report(DATA / "pilot.json")
        self.controls(data, window.audit, [
            lambda r: r["controls"]["other_root"].update(grants_restored=1),
            lambda r: r.update(seed=1),
            lambda r: r["samples"][0]["order"].reverse(),
            lambda r: r["samples"][0]["arms"]["legacy"].update(launches=1),
            lambda r: r["samples"][1]["arms"]["native"].update(result_sha256="0" * 64),
            lambda r: r["tools"]["candidate"].update(version="bh 5.0.0-alpha.7"),
            lambda r: r["summary"]["native"]["wall_ns"].update(p95=1),
            lambda r: r["expected"][0].update(latest=r["expected"][2]["latest"]),
            lambda r: r["samples"].pop(),
        ])

    def test_directory_when_the_top_page_is_real(self):
        data = json.loads((DATA / "cursor-10k.json").read_bytes(), object_pairs_hook=cursor.unique)
        self.assertEqual(data.pop("sha256"), cursor.digest(data))
        self.controls(data, cursor.audit, [
            lambda r: r.update(initial="0" * 64),
            lambda r: r.update(checked_pages=2),
            lambda r: r["samples"][0].__setitem__(2, True),
            lambda r: r["samples"][1].__setitem__(1, "AA"),
            lambda r: r["samples"][2].__setitem__(5, 0),
            lambda r: r["samples"].pop(),
            lambda r: r["summary"]["mixed_sessions"]["wall_ns"].update(faster=456),
        ])


if __name__ == "__main__":
    unittest.main()

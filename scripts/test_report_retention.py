"""Paced report regression tests with a synthetic ten-terminal fixture."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import report_retention as report


def encode(rows):
    return b"".join(json.dumps(r).encode() + b"\n" for r in rows)


def fixture():
    header = dict(schema="bolt.terminal-churn/1", script=report.check_churn.PAGED,
                  binary="f"*64, pages=3, interval_ms=300000, size_mib=4, warmups=5,
                  cycles=2, page_bytes=12288, cpu="Fixture", kernel="test", machine="x86_64")
    counters = dict(Rss=1400, Pss=500, Pss_Anon=300, Pss_File=200, Pss_Shmem=0, SwapPss=0,
                    fds=4, threads=3, approx_hwm_kib=1800)
    warm = [counters.copy() for _ in range(10)]
    reply = [c*64 for c in "abc"]
    opening = dict(event="warm", sessions=10, warm=warm, initial=warm, reply=reply,
                   source=report.check_churn.source_hash(4))
    rows = [header, opening]
    for i in (1, 2):
        sample = deepcopy(warm)
        sample[0].update(Pss=500+i, Pss_Anon=302+i, Pss_File=198)
        sample[1].update(fds=6-i, threads=5-i)
        rows.append(dict(event="prompt", sessions=10, round=i, reply=reply, processes=sample,
                         elapsed_ns=i*1_000_000, at_ns=i*300_000_000_000))
    rows.append(dict(event="summary", sessions=10, duration_ns=600_003_000_000,
                     latency_ns=dict(n=2, p50=1_000_000, p95=2_000_000), max_fd_delta=1,
                     prompt_pss_peak_kib=5002, pss_warm_kib=5000, pss_last_kib=5001,
                     pss_growth_kib=[1] + [0]*9, fds_growth=[0]*10, threads_growth=[0]*10,
                     approx_process_hwm_kib=[1800]*10))
    return rows


class RetentionReport(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "capture.jsonl"
        self.rows = fixture()
        self.profile = ("Example", "test.jsonl", 2, sha256(encode(self.rows[:2])).hexdigest())

    def audit(self, rows, *, progress=False):
        self.path.write_bytes(encode(rows))
        return report.audit(self.path, self.profile, progress=progress)

    def test_distinct_prompt_and_quiescent_metrics(self):
        run = self.audit(self.rows)
        self.assertEqual(report.status([run]), 0)
        self.assertEqual(run["capture_sha256"], sha256(encode(self.rows)).hexdigest())
        self.assertEqual(run["total_pages"], 60)
        self.assertEqual(run["last_prompt_pss_kib"], 5002)
        self.assertEqual(run["pss_last_kib"], 5001)
        self.assertEqual(run["prompt_anon_delta_kib"], 4)
        self.assertEqual(run["prompt_file_delta_kib"], -2)
        self.assertEqual(run["max_fd_delta"], 1)
        self.assertEqual(run["max_extra_threads"], 1)
        summary = "\n".join(report.markdown([run]))
        self.assertIn("1.000 | 2.000 | Passed", summary)
        self.assertIn("40 → 40 | 30 → 30", summary)

    def test_no_confirmation_from_missing_summary(self):
        for stop in (2, 3, 4):
            with self.subTest(stop=stop):
                prefix = self.rows[:stop]
                with self.assertRaises(ValueError):
                    self.audit(prefix)
                run = self.audit(prefix, progress=True)
                self.assertFalse(run["complete"])
                self.assertIsNone(run["final_guard"])
                self.assertNotIn("pss_last_kib", run)
                self.assertEqual(report.status([run]), 5)
                self.assertIn("Incomplete", "\n".join(report.markdown([run])))

    def test_one_controller_can_fail_guard(self):
        for field in ("pss_growth_kib", "fds_growth", "threads_growth"):
            with self.subTest(field=field):
                rows = deepcopy(self.rows)
                rows[-1][field][1] = 2048 if field == "pss_growth_kib" else 1
                rows[-1]["pss_last_kib"] = 5000 + sum(rows[-1]["pss_growth_kib"])
                run = self.audit(rows)
                self.assertFalse(run["final_guard"])
                self.assertEqual(report.status([run]), 1)
                self.assertIn("Failed", "\n".join(report.markdown([run])))

    def test_foreign_identity_replay_and_end_counters(self):
        for index, key, value in ((0, "binary", "a"*64), (1, "reply", ["b"*64]*3),
                                  (2, "at_ns", 1), (2, "elapsed_ns", True),
                                  (3, "reply", self.rows[2]["reply"][::-1]),
                                  (-1, "prompt_pss_peak_kib", 5001),
                                  (-1, "fds_growth", [-4]+[0]*9)):
            with self.subTest(index=index, key=key):
                rows = deepcopy(self.rows)
                rows[index][key] = value
                with self.assertRaises(ValueError):
                    self.audit(rows, progress=True)

    def test_repeated_metric(self):
        self.path.write_bytes(encode(self.rows).replace(b'"round": 1', b'"round": 2, "round": 1'))
        with self.assertRaisesRegex(ValueError, "Repeated JSON field"):
            report.audit(self.path, self.profile)

    def test_only_selected_profiles_and_all_expected_inputs(self):
        self.assertEqual(len(list(report.captures([], False))), 3)
        four = list(report.captures([], True))
        path, profile = four[-1]
        self.assertEqual(path, report.ROOT / "alpha9/terminal/soak.jsonl")
        self.assertEqual(profile[2], 252)
        paths = [p for p, _ in four]
        self.assertEqual(list(report.captures(paths, True)), four)
        for supplied, selected in ((paths[:-1], True), (paths, False)):
            with self.assertRaisesRegex(ValueError, "Supply the captures"):
                list(report.captures(supplied, selected))
        with self.assertRaisesRegex(ValueError, "recording identity"):
            self.path.write_bytes(encode(self.rows))
            report.audit(self.path, profile)

    def test_torn_and_oversize_capture(self):
        for data in (encode(self.rows)[:-1], b" "*report.LIMIT + b"\n"):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                report.audit(self.path, self.profile, progress=True)


if __name__ == "__main__":
    unittest.main()

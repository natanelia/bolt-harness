"""Replay only pinned captures. No clients, scripts from the trial, or models run."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import check_release10 as gate
import report_files10 as report
from report_files9 import Capture, check_profile, reference, workload
import bench_cli


class FileStudy(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = gate.records(report.LAB)
        cls.folder = report.LAB / "files"
        cls.head, _ = reference(cls.folder)
        cls.pins = report.releases(cls.release)
        cls.raw = list(Capture(cls.folder / report.TREE).records())

    def test_latest_trial_uses_its_immediate_predecessor(self):
        import check_release11
        import check_release12
        current = check_release12.records()
        pins = report.releases(current)
        self.assertEqual(pins["control"]["sha256"], check_release11.EXECUTABLE)
        self.assertEqual(pins["trial"]["sha256"], check_release12.EXECUTABLE)
        with self.assertRaises(ValueError):
            report.earlier.bind(self.head, pins)

    def test_recorded_comparison_has_one_parallel_condition(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("Unexpected executable")):
            result = report.replay(self.release)
        self.assertEqual(result["schema"], "bolt.file-report/2")
        self.assertEqual(len(result["searches"]), 6)
        self.assertEqual([k for k, s in result["searches"].items() if "parallel_ns" in s], [report.TREE])
        tree = result["searches"][report.TREE]
        self.assertEqual(tree["wall_ns"]["codex4"]["bolt_lower"], 1)
        self.assertEqual(tree["parallel_ns"]["codex4"]["bolt_lower"], 56)
        self.assertEqual(tree["parallel_ns"]["group"]["bolt_lower"], 96)
        self.assertEqual(tree["pss_kib"]["parallel"]["n"], 100)
        self.assertEqual(result["excerpts"]["wall_ns"]["codex"]["bolt_lower"], 99)
        self.assertEqual(report.markdown(result), (self.folder / "README.md").read_text())

    def test_reject_wrong_reader_cohort_and_driver(self):
        initial, *_, final = self.raw
        for change in (dict(arms=[a for a in initial["arms"] if a != "parallel"]),
                       dict(files=1024), dict(script="0"*64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_profile(dict(initial, **change), final, self.head, self.pins, 4096, 8192, False,
                              historical=False)
        with self.assertRaises(ValueError):
            check_profile(initial, final, self.head, self.pins, 4096, 8192, False)

    def test_parallel_requires_two_whole_walks_and_consistent_memory(self):
        with TemporaryDirectory() as root:
            path = Path(root) / report.TREE
            rows = deepcopy(self.raw)
            index = next(i for i, row in enumerate(rows) if row.get("arm") == "parallel" and row["trial"] == 15)
            for change in (dict(passes=[8192, 8180]), dict(readers=1),
                           dict(process=dict(rows[index]["process"], Pss=0)), dict(calls_ns=[True])):
                rows[index] = dict(self.raw[index], **change)
                path.write_bytes(b"".join(bench_cli.encode(r) for r in rows))
                with self.subTest(update=change), self.assertRaises(ValueError):
                    workload(path, self.head, self.pins, 4096, 8192, historical=False)

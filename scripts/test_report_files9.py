"""Exercise the same file-study reader on the pinned alpha.8 and alpha.7 pair."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import audit_platforms as old
import audit_platforms8 as trial
import bench_direct_call
import report_files9 as report


class FileEvidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = trial.LAB / "files"
        cls.pins = dict(control=dict(version=old.VERSION, sha256=old.LINUX_SHA),
                        trial=dict(version=trial.VERSION, sha256=bench_direct_call.BINARY, bytes=7524384))
        cls.head, _ = report.reference(cls.folder)
        cls.small = list(report.Capture(cls.folder / "find-128-1.jsonl").records())

    def test_archived_pair_and_memory_units(self):
        result = report.replay(self.folder, self.pins)
        self.assertEqual(len(result["searches"]), 6)
        large = result["searches"]["find-32768-1.jsonl"]
        self.assertEqual(large["wall_ns"]["codex4"]["bolt_lower"], 99)
        self.assertEqual(large["pss_kib"]["group"], dict(n=100, p50=3456, p95=3456))
        self.assertEqual(result["excerpts"]["workload"]["output_bytes"], 2048)
        mem = result["peak"]["maxrss_kib"]
        self.assertEqual(mem["bolt"], dict(n=100, p50=3264, p95=3268))
        self.assertEqual(mem["control"]["paired_delta"]["p50"], 236)
        text = report.markdown(json.loads(json.dumps(result, sort_keys=True)))
        self.assertIn("99 · 0.621×", text)
        self.assertIn("3.375 / 3.375", text)
        self.assertIn("3264 / 3268", text)

    def test_median_of_ratios_and_ties(self):
        # p50(Bolt) / p50(peer) is 1, but the median paired ratio is 0.5.
        ratio = report.summarize(dict(bolt=[1]*45+[2]*55, peer=[2]*55+[4]*45), "bolt")["peer"]
        self.assertEqual(ratio["paired_ratio"], dict(n=100, p50=0.5, p95=1))
        self.assertEqual(ratio["bolt_lower"], 90)
        with self.assertRaises(ValueError):
            report.summarize(dict(bolt=[1]*99), "bolt")

    def test_missing_or_extra_capture(self):
        for names in ([p for p in self.folder.glob("*.jsonl") if p.name != "read-peak.jsonl"],
                      [*self.folder.glob("*.jsonl"), Path("retry.jsonl")]):
            with mock.patch.object(Path, "glob", return_value=names), self.assertRaisesRegex(ValueError, "cohort"):
                report.replay(self.folder, self.pins)

    def test_changed_commands_and_control(self):
        h, *_, end = report.Capture(self.folder / "read-peak.jsonl").records()
        for fields in (("driver", "source"), ("driver", "executable"), ("binaries", "control", "sha256"),
                       ("binaries", "bolt", "version"), ("initial", "memory_limit")):
            changed = deepcopy(h)
            target = changed
            for part in fields[:-1]:
                target = target[part]
            target[fields[-1]] = "a" * 64
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                report.check_profile(changed, end, self.head, self.pins, 32768, None, True)
        for edit in ("bytes", "sha256", "version"):
            pins = deepcopy(self.pins)
            pins["trial"][edit] = 0
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "selected release"):
                report.bind(self.head, pins)

    def test_wrong_profile_before_timing(self):
        for field, change in (("cpu", "other"), ("arch", "arm64"), ("cycles", 99), ("script", "f"*64),
                              ("files", True), ("codex_ready_ns", -1), ("quota", "max 100000"),
                              ("arms", ["group", "four", "rg1", "rg4"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.check_profile(dict(self.small[0], **{field: change}), self.small[-1], self.head,
                                     self.pins, 128, 1, False)

    def test_missing_mismatch_and_reordered_rows(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "sample"
            for change in ("trial", "order", "missing", "memory", "match", "count", "binary", "negative"):
                rows = deepcopy(self.small)
                group = next(r for r in rows if r.get("arm") == "group" and r["trial"])
                if change == "trial":
                    group["trial"] = True
                elif change == "order":
                    rows[1], rows[2] = rows[2], rows[1]
                elif change == "missing":
                    rows.pop(3)
                elif change == "memory":
                    group["process"]["Pss_File"] = 0
                elif change == "match":
                    group["output"] = "e" * 64
                elif change == "count":
                    rows[0]["results"]["value_absent"] = ["events.ts", 1, 13, "wrong"]
                elif change == "binary":
                    rows[0]["binaries"]["rg"]["sha256"] = "a" * 64
                else:
                    group["process"]["Pss_Shmem"] = -1
                path.write_bytes(b"".join(map(report.bench_cli.encode, rows)))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    report.workload(path, self.head, self.pins, 128, 1)

    def test_duplicate_field_rejected(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "sample"
            path.write_bytes(b'{"arm":"group","arm":"group"}\n')
            with self.assertRaisesRegex(ValueError, "Invalid file measurement"):
                list(report.Capture(path).records())

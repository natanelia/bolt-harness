"""Replay and tamper checks for the alpha.11 checkout study. No guest or peer."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_pricing9 as historical
import check_pricing10 as previous
import check_pricing11 as study
import check_release11 as release


class Pricing11(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / study.REPAIR
        self.path.parent.mkdir()
        shutil.copyfile(release.LAB / study.REPAIR, self.path)
        shutil.copytree(release.LAB / study.FOLDER, self.folder / study.FOLDER)
        self.report = self.folder / "pricing/report.json"
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Replay started a process")))

    def test_five_distinct_tasks_and_historical_replay(self):
        version = historical.release.VERSION
        old = previous.release
        result = study.replay(self.folder)
        self.assertEqual(result["binary"], release.EXECUTABLE)
        self.assertEqual(result["original_alternate"], ("verified", 4, 4))
        self.assertEqual(result["expanded_alternate"], ("failed", 16, 18))
        self.assertEqual(result["expanded_repair"], ("verified", 18, 18))
        traces = study.load(self.report)["runs"]
        self.assertEqual(len({result["repair"], result["recheck"], *(row["task"] for row in traces.values())}), 5)
        self.assertEqual(historical.release.VERSION, version)
        self.assertIs(previous.driver().release, old)
        earlier = previous.replay(old.LAB, old.records(old.LAB))
        self.assertNotEqual(result["checker"], earlier["checker"])
        self.assertNotEqual(result["binary"], earlier["binary"])
        self.assertEqual(result["export"], earlier["export"])
        with self.assertRaises(ValueError):
            study.replay(old.LAB)

    def test_untrusted_binary_rejected_before_use(self):
        with self.assertRaisesRegex(ValueError, "executable"):
            study.capture(self.folder / "unused", Path(__file__))
        self.assertFalse((self.folder / "unused").exists())

    def test_wrong_release_and_changed_recorder(self):
        original = self.report.read_bytes()
        for field in ("controller", "wrapper", "shared", "peer", "addons", "handbook", "producer"):
            report = json.loads(original)
            report[field] = "0" * len(report[field])
            self.report.write_text(json.dumps(report))
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.replay(self.folder)

    def test_rehashed_pair_still_requires_the_counters_and_guest(self):
        original = self.path.read_bytes()
        for field, value in (("schema", "bolt.addon-repair/1"), ("exchanges", []),
                             ("fix.usage.cache.observed_hit_rate", 1), ("fix.usage.transport.request_bodies", True),
                             ("fix.critical_path.included_in_guest.qemu_us", 0),
                             ("check.critical_path.guest_host_intervals.restarts", 1)):
            target = pair = json.loads(original)
            *parents, leaf = field.split(".")
            for key in parents:
                target = target[key]
            target[leaf] = value
            self.path.write_text(json.dumps(pair))
            report = study.load(self.report)
            report["repair_sha256"] = study.sha(self.path)
            self.report.write_text(json.dumps(report))
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.replay(self.folder)

    def test_rehashed_trace_cannot_invent_guest_or_verdict(self):
        case = "alternate-boundaries"
        trace = self.folder / "pricing" / (case + ".jsonl")
        original = trace.read_bytes()
        for key in ("guest", "grade"):
            rows = list(map(json.loads, original.splitlines()))
            receipt = rows[-1]["receipt"]
            if key == "guest":
                receipt["critical_path"]["included_in_guest"]["driver_us"] = False
            else:
                receipt["after"]["passed"] = rows[-2]["data"]["passed"] = 18
            trace.write_bytes(b"".join(json.dumps(row, sort_keys=True, ensure_ascii=False,
                                                    separators=(",", ":")).encode() + b"\n" for row in rows))
            record = study.load(self.report)
            record["runs"][case]["sha256"] = study.sha(trace)
            self.report.write_text(json.dumps(record))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "guest evidence|Unexpected result"):
                study.replay(self.folder)

    def test_no_linked_or_unexpected_evidence(self):
        extra = self.report.parent / "extra.json"
        extra.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            study.replay(self.folder)
        extra.unlink()
        self.path.unlink()
        self.path.parent.rmdir()
        self.path.parent.symlink_to(release.LAB / "offline")
        with self.assertRaisesRegex(ValueError, "Linked"):
            study.replay(self.folder)

    def test_release_and_distribution_must_match_all_files(self):
        build = release.records()
        result = study.audit_report(self.folder, build)
        self.assertTrue(result["scripted"])
        self.assertFalse(result["bundled"])
        self.assertEqual(result["checker"], build.checker)
        with self.assertRaisesRegex(ValueError, "checkout build"):
            study.audit_report(self.folder, replace(build, checker="0" * 64))
        dist = SimpleNamespace(common={build.series + name: study.sha(self.folder / name) for name in study.FILES})
        self.assertEqual(study.audit_report(self.folder, build, dist), dict(result, bundled=True))
        del dist.common[build.series + "pricing/checkout.patch"]
        with self.assertRaisesRegex(ValueError, "Packaged repair"):
            study.audit_report(self.folder, build, dist)


if __name__ == "__main__":
    unittest.main()

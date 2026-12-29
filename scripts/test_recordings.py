#!/usr/bin/env python3
"""Check evidence validation on small, deliberately damaged local copies.

No guest, service, CLI process or model checker runs during these tests.
"""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import report
from console_evidence import console_evidence


class TemporaryRecordings(unittest.TestCase):
    def setUp(self):
        self.summary = report.acceptance()
        tmp = tempfile.TemporaryDirectory(prefix="bolt-recording-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(report.ACCEPTANCE, self.root/"acceptance")
        (self.root/"trials").mkdir()
        self.source = report.EVIDENCE
        for field, path in [("EVIDENCE", self.root), ("ACCEPTANCE", self.root/"acceptance")]:
            replace = patch.object(report, field, path)
            replace.start()
            self.addCleanup(replace.stop)

    def log(self, name):
        path = Path("trials") / (name+".jsonl")
        rows = [json.loads(line) for line in (self.source/path).read_bytes().splitlines()]
        return self.root/path, rows

    @staticmethod
    def emit(path, rows):
        path.write_bytes(b"".join(json.dumps(r, separators=(",", ":")).encode()+b"\n" for r in rows))


class Recordings(TemporaryRecordings):
    def test_export_checksum_and_candidate_identity(self):
        path = self.root / "acceptance/python-patch/change.patch"
        path.write_bytes(path.read_bytes()+b"\n")
        with self.assertRaisesRegex(ValueError, "Wrong export patch"):
            report.acceptance()
        path.write_bytes((self.source/"acceptance/python-patch/change.patch").read_bytes())
        path = path.with_name("COMPLETE")
        path.write_bytes(b"0"*64)
        with self.assertRaisesRegex(ValueError, "Broken export"):
            report.acceptance()

    def test_relabelled_attempts_cannot_pass(self):
        path = self.root / "acceptance/both-removed.json"
        terminal = report.read_json(path)
        terminal["status"] = terminal["receipt"]["status"] = "verified"
        path.write_text(json.dumps(terminal), encoding="ascii")
        with self.assertRaisesRegex(ValueError, "Unexpected trial status"):
            report.acceptance()

    def test_trial_host_order_and_summary(self):
        path, rows = self.log("ask")
        self.emit(path, rows)
        report.trials("ask", self.summary)
        rows[2], rows[3] = rows[3], rows[2]
        self.emit(path, rows)
        with self.assertRaisesRegex(ValueError, "Trial sequence mismatch"):
            report.trials("ask", self.summary)
        rows[2], rows[3] = rows[3], rows[2]
        rows[0]["hardware"]["cpu"] = "another host"
        self.emit(path, rows)
        with self.assertRaisesRegex(ValueError, "measurement host"):
            report.trials("ask", self.summary)
        rows[0]["hardware"] = self.summary["hardware"]
        rows[-1]["summary"]["release"]["elapsed_p95_us"] = 1
        self.emit(path, rows)
        with self.assertRaisesRegex(ValueError, "Summary mismatch"):
            report.trials("ask", self.summary)

    def test_console_transcripts_bind_control_event_and_exit_to_build(self):
        folder = self.source / "platforms"
        builds = [json.loads(line) for line in (folder/"builds.jsonl").read_bytes().splitlines()[1:]]
        for label in ("linux-x86_64", "windows-x86_64", "windows-arm64"):
            with self.subTest(profile=label):
                digest = next(row["sha256"] for row in builds if row["label"] == label)
                log = (folder/f"{label}-console.txt").read_text(encoding="utf-8")
                console_evidence(log, label, digest)
                with self.assertRaisesRegex(ValueError, "Wrong console test binary"):
                    console_evidence(log, label, "0"*64)
                for old, new in (("CONSOLE-PASS", ""), ("exit 130", "exit 0"),
                                 ("80438 answer bytes", "2048 answer bytes")):
                    with self.assertRaises(ValueError):
                        console_evidence(log.replace(old, new), label, digest)
                if label.startswith("windows"):
                    with self.assertRaises(report.ci.Unknown):
                        partial = [s for s in log.splitlines() if '"event":"terminal"' not in s]
                        console_evidence("\n".join(partial), label, digest)
                    with self.assertRaises(ValueError):
                        console_evidence(log.replace('"exit":130', '"exit":0'), label, digest)

    def test_memory_count_requires_a_real_sample(self):
        path, rows = self.log("memory")
        self.emit(path, rows)
        report.memory_trials(self.summary["sha256"])
        sample = next(r for r in rows[1:-1] if r["simultaneous_samples"] > 0)
        sample["estimated_group_pss_kib"] = sample["largest_process_pss_kib"]-1
        self.emit(path, rows)
        with self.assertRaisesRegex(ValueError, "Invalid resident memory"):
            report.memory_trials(self.summary["sha256"])


class CompleteRecordings(TemporaryRecordings):
    # Only the final release includes both arms of the full paired experiment.
    def test_image_bound_to_completed_comparison(self):
        path, rows = self.log("release-paired")
        self.emit(path, rows)
        report.trials("release-paired", self.summary)
        run = next(r for r in rows[1:-1] if r["arm"] == "bytecode" and r["qualified"])
        # A recording where every successful run used the same wrong input
        # can still look internally consistent. Check the bundled bytes.
        for field in ("base", "candidate"):
            with self.subTest(changed=field):
                changed = [rows[0], *[{**r, field: "0"*64} for r in rows[1:-1]], rows[-1]]
                self.emit(path, changed)
                with self.assertRaisesRegex(ValueError, "bundled base or candidate"):
                    report.trials("release-paired", self.summary)
        run["command_hash"] = self.summary["runs"][0]["receipt"]["contract"]["digest"]
        self.emit(path, rows)
        with self.assertRaisesRegex(ValueError, "different checker"):
            report.trials("release-paired", self.summary)

    def test_model_results_require_original_inputs_and_counterexamples(self):
        for name in ("formal/results.json", "platforms/linux-guard-tests.json", "trials/filter-matrix.jsonl"):
            (self.root/name).parent.mkdir(exist_ok=True)
            shutil.copyfile(self.source/name, self.root/name)
        path = self.root/"formal/results.json"
        digest = self.summary["sha256"]
        report.formal_evidence(digest)
        for area, item, key, value, error in [
            ("models", "BoltOutput", "depth", 0, "State coverage changed"),
            ("mutations", "accept-clear-all", "invariant", "Other", "expected counterexample"),
            ("mutations", "join-stalled-output", "states", [], "expected counterexample"),
            ("mutations", "skip-plan-flush", "engines", ["tlc"], "Incomplete engine comparison"),
        ]:
            with self.subTest(variant=item):
                saved = report.read_json(self.source/"formal/results.json")
                saved[area][item][key] = value
                path.write_text(json.dumps(saved), encoding="ascii")
                with self.assertRaisesRegex(ValueError, error):
                    report.formal_evidence(digest)
        shutil.copyfile(self.source/"formal/results.json", path)
        stream = self.root/"acceptance/python-recipe.events.jsonl"
        raw = stream.read_bytes().splitlines(keepends=True)
        stream.write_bytes(b"".join(raw[:-1]))
        with self.assertRaises(report.ci.Unknown):
            report.formal_evidence(digest)


if __name__ == "__main__":
    unittest.main()

"""Offline controls for the lane fixture, independent checker and serial path explanation."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_lanes as audit

CAPTURE = Path(os.getenv("BOLT_LANES_EVIDENCE", audit.LAB))
BINARY = Path(os.environ["BOLT_LANES_BINARY"]) if "BOLT_LANES_BINARY" in os.environ else None


def operation(rows, name):
    return next(e["data"] for e in rows if e.get("operation") == name)


class LaneAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tasks, cls.checker, cls.image = audit.context(CAPTURE, BINARY)
        cls.runs = {label: audit.stream(CAPTURE, label, tasks[label]) for label in tasks}
        cls.traces = {k: audit.stream(CAPTURE, k + ".trace", tasks[k]) for k in ("scripted", "correct")}
        mode = operation(cls.traces["correct"], "impact")["changed"][0]["before"]["mode"]
        cls.cases, cls.proof = audit.oracle(cls.checker, mode)

    def test_complete_run(self):
        times = audit.audit(CAPTURE, BINARY)
        self.assertEqual(times["correct"]["rejected_check_us"], 0)
        self.assertGreater(times["scripted"]["rejected_check_us"], 0)
        for summary in times.values():
            self.assertLessEqual(summary["longest_us"], summary["first_eligible_us"])
            self.assertLessEqual(summary["guest_attach_us"], summary["guest_stages_us"])
            self.assertLessEqual(summary["guest_stages_us"], summary["elapsed_us"])

    def test_wrong_binary_or_checker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = json.loads((CAPTURE / "report.json").read_bytes())
            manifest = root / "platforms"
            manifest.mkdir()
            (manifest / "builds.jsonl").write_text(json.dumps(dict(schema="bolt.build/1", checkpoint=True)) + "\n"
                + json.dumps(dict(label="linux-x86_64", target="x86_64-unknown-linux-musl",
                                  exit=0, sha256=report["binary"])) + "\n")
            folder = root / "lanes"
            folder.mkdir()
            if CAPTURE.resolve() == audit.LAB:
                # A copy in an arbitrary folder belongs to the current controller.
                (folder / "report.json").write_bytes((CAPTURE / "report.json").read_bytes())
                current = audit.platforms.source_inputs()
                with patch.object(audit, "ROOT", root), patch.object(audit.platforms, "current_inputs", return_value=current):
                    self.assertEqual(audit.context(folder, None)[1], self.checker)
                    current["src/main.rs"] += b"\n"
                    with self.assertRaisesRegex(ValueError, "Changed verifier"):
                        audit.context(folder, None)
                # Exercise the following mutations against the archived bytes.
                self.enterContext(patch.object(audit, "LAB", folder.resolve()))
            for key in (None, "checker", "binary", "contract", "source", "script"):
                changed = {**report, **({key: "f"*64} if key else {})}
                (folder / "report.json").write_text(json.dumps(changed, indent=2, sort_keys=True) + "\n")
                if key:
                    with self.subTest(field=key), self.assertRaises(ValueError):
                        audit.context(folder, None)
                else:
                    self.assertEqual(audit.context(folder, None)[1], self.checker)

    def test_terminal_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = (CAPTURE / "correct.jsonl").read_bytes()
            task = self.runs["correct"][0]["task"]
            for bad in (raw[:-1], raw + raw, raw.replace(task.encode(), b"a"*32),
                        raw.replace(b'"event":"plan"', b'"event":"terminal","event":"plan"')):
                (root / "correct.jsonl").write_bytes(bad)
                with self.assertRaises(ValueError):
                    audit.stream(root, "correct", task)

    def reject_run(self, label, rows):
        with self.assertRaises(ValueError):
            audit.outcome(rows, label, self.checker, self.image, self.cases, self.proof)

    def test_typed_outputs_even_when_both_grade_copies_agree(self):
        for label in ("clear", "mutate", "correct"):
            for key, value in (("observed_digest", "0"*64), ("failures", ["different case"]),
                               ("skips", 1), ("skips", False)):
                with self.subTest(label=label, field=key):
                    rows = deepcopy(self.runs[label])
                    rows[-2]["data"][key] = rows[-1]["receipt"]["after"][key] = value
                    self.reject_run(label, rows)
        for label, unchanged in (("clear", False), ("mutate", True)):
            rows = deepcopy(self.runs[label])
            rows[-2]["data"]["example"]["arguments_unchanged"] = unchanged
            rows[-1]["receipt"]["after"]["example"]["arguments_unchanged"] = unchanged
            self.reject_run(label, rows)

    def test_authority_and_delivery(self):
        for key, value in (("host_changes", True), ("review", "approved"), ("unresolved_effects", ["pending"]),
                           ("patch_digest", "0"*64), ("base", "0"*64), ("runner", "untrusted")):
            rows = deepcopy(self.runs["correct"])
            rows[-1]["receipt"][key] = value
            with self.subTest(field=key):
                self.reject_run("correct", rows)
        rows = deepcopy(self.runs["stale"])
        rows[-1]["receipt"]["usage"]["guest_attempts"] = 1
        self.reject_run("stale", rows)
        rows = deepcopy(self.runs["scripted"])
        rows[-1]["receipt"]["usage"]["billed_microusd"] = 0
        self.reject_run("scripted", rows)

    def test_retry_must_use_new_revision(self):
        rows = deepcopy(self.runs["scripted"])
        decision = [e for e in rows if e["event"] == "decision_required"][-1]
        decision["revision"] = rows[0]["base"]
        self.reject_run("scripted", rows)

    def reject_trace(self, rows):
        with self.assertRaises(ValueError):
            audit.trace(rows, self.runs["scripted"][-1]["receipt"], self.cases, self.proof)

    def test_durable_patch_and_examples(self):
        for change in ("diff", "mode", "grade", "stale", "receipt"):
            rows = deepcopy(self.traces["scripted"])
            if change == "diff":
                rows[1]["part"] = self.proof["clear"]["patch"]
            elif change == "mode":
                operation(rows, "impact")["changed"][0]["after"]["mode"] = "0755"
            elif change == "grade":
                obligation = next(e["data"] for e in rows if e.get("data", {}).get("id") == "candidate.2")
                obligation["evidence_refs"] = [self.proof["clear"]["grade"]["observed_digest"]]
            elif change == "stale":
                lookup = next(e["data"] for e in rows if e.get("data", {}).get("id") == "lookup.1")
                lookup["state"] = "supported"
            else:
                rows[-1]["receipt"]["task"] = "0"*32
            with self.subTest(change=change):
                self.reject_trace(rows)

    def test_span_integrity(self):
        for key, value in (("parents", []), ("revision", "f"*64), ("finish_us", -1), ("charge_microusd", 1)):
            rows = deepcopy(self.traces["scripted"])
            candidate = next(e["data"] for e in rows if e.get("data", {}).get("operation") == "candidate")
            candidate[key] = value
            with self.subTest(field=key):
                self.reject_trace(rows)
        rows = deepcopy(self.traces["scripted"])
        operation(rows, "check_work")["rejected_us"] = 0
        self.reject_trace(rows)
        rows = deepcopy(self.traces["scripted"])
        rows.pop(-2)
        self.reject_trace(rows)

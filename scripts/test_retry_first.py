"""Offline replay and negative controls for the retry-order guest measurements."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_retry_first as lab


class RetryFirstAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = Path(__file__).resolve().parents[1] / "evidence/development/retry-first"
        cls.data = {}
        for path in sorted(cls.files.glob("*.jsonl")):
            with path.open() as f:
                rows = list(map(json.loads, f))
            h = rows[0]
            key = (h["language"], h["case"], h["launcher"])
            cls.data[key] = (path, rows)

    def test_paired_cost_and_retained_revision(self):
        seen = set()
        identities = {}
        for (lang, case, launcher), (path, rows) in self.data.items():
            with self.subTest(path=path), contextlib.redirect_stdout(io.StringIO()):
                edits = rows[0].get("edits", 3)
                identifiers = identities.setdefault(edits, set())
                identifiers.add(rows[0]["binary"])
                seen.add((edits, lang, case))
                result = lab.audit(path)
                self.assertEqual([result[k]["receipt"]["usage"]["guest_attempts"]
                                  for k in ("fast", "retry", "recheck")],
                                 [n-(3 if edits == 2 and i < 2 else 0)
                                  for i, n in enumerate([12, 10, 6] if case == "repeat" else [10, 11, 6])])
        self.assertEqual({k: len(v) for k, v in identities.items()}, {3: 1, 2: 1})
        self.assertTrue({(3, a, b) for a in lab.LANGUAGES for b in lab.CASES} <= seen)
        self.assertEqual({c for e, _, c in seen if e == 2}, set(lab.CASES))

    def test_order_membership_and_obligation(self):
        for key, (_, rows) in self.data.items():
            for fault in ("position", "member", "hint", "schedule", "missing", "verdict", "count",
                          "recovery", "eligibility", "cost", "obligation", "guest", "timing"):
                with self.subTest(key=key, fault=fault):
                    earlier = rows[0]["schema"] == "bolt.retry-first/1"
                    row = copy.deepcopy(next(r for r in rows if r.get("label") in ("repair", "rejected")
                                             and r["arm"] == "retry"))
                    r = row["receipt"]
                    events = row["replay"]["events"]
                    notice = next(n for n in row["required"] if n.get("retry"))
                    check = next(e for e in events if e["kind"] == "check" and "retry_test" in e)
                    if fault == "position":
                        notice["position"] = 3
                    if fault == "member":
                        notice["member"] = 1
                    if fault == "hint":
                        check.pop("retry_test")
                    if fault == "schedule":
                        r["first_tests"].clear()
                    if fault == "missing":
                        row["grades"][2]["not_run"].clear()
                    if fault == "verdict":
                        row["grades"][2]["failures"].clear()
                    if fault == "count":
                        row["grades"][2]["passed"] = 3
                    if fault == "recovery":
                        row["replay"]["grants_restored"] = 1
                    if fault == "eligibility":
                        r["first_eligible_us"] = 0
                    if fault == "cost":
                        r["usage"]["chatgpt_requests"] = 1
                    if fault == "obligation":
                        next(e for e in row["trace"] if e.get("operation") == "obligation"
                             and e["data"]["id"] == "candidate.3")["data"]["evidence_refs"].clear()
                    if fault == "guest":
                        if key[2] == "group":
                            next(e for e in events if e["kind"] == "guest_member")["index"] = 3
                        else:
                            next(e for e in events if e["kind"] == "settled")["effect"] = "wrong"
                    if fault == "timing":
                        row["wall_us"] = r["elapsed_us"] - 1
                    with self.assertRaises(ValueError):
                        lab.validate(row, earlier=earlier)

    def test_missing_stream_is_retained_and_never_completes_a_trial(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"partial.jsonl"
            failure = dict(event="terminal", exit=5, receipt=dict(status="partial"))
            with patch.object(lab, "invoke", return_value=[failure]) as invoke:
                with self.assertRaisesRegex(RuntimeError, "exit 5"):
                    lab.capture(Path(__file__), path, "javascript", "change", "file", "fast", 2)
                invoke.assert_called_once()
            header, aborted = map(json.loads, path.read_text().splitlines())
            self.assertEqual(header["edits"], 2)
            self.assertEqual(aborted["terminal"], failure)
            self.assertTrue(aborted["interrupted"] and aborted["unchanged"])
            with self.assertRaises(ValueError):
                lab.audit(path)

    def test_short_failure_displays_the_original_file_number(self):
        for key, (_, rows) in self.data.items():
            if rows[0].get("edits") != 2:
                continue
            for change in ("order", "file", "evidence", "time", "spans"):
                with self.subTest(key=key, change=change):
                    row = copy.deepcopy(next(r for r in rows if r.get("label") == "rejected" and r["arm"] == "retry"))
                    if change == "order":
                        row["history"][-1]["tested_files"][0] = 1
                    if change == "file":
                        row["terminal_history"] = row["terminal_history"].replace("failed in file", "failed in slot")
                    if change in ("time", "spans"):
                        totals = next(e["data"] for e in row["trace"] if e.get("operation") == "check_work")
                        if change == "time":
                            totals["rejected_us"] = 0
                        else:
                            totals["attempts"][-1]["span_ids"].pop()
                    if change == "evidence":
                        missing = next(e["data"] for e in row["trace"] if e.get("operation") == "obligation"
                                       and e["data"]["id"] == "candidate.2")
                        missing["state"] = "supported"
                        missing["evidence_refs"] = [row["grades"][-1]["observed_digest"]]
                    with self.assertRaises(ValueError):
                        lab.validate(row)

    def test_recheck_is_bound_and_cannot_turn_green(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "audit.jsonl"
            for key, (_, rows) in self.data.items():
                for change in ("drop", "other", "original", "green", "wrong_branch", "sequence", "reused"):
                    with self.subTest(key=key, change=change):
                        samples = copy.deepcopy(rows)
                        child = next(r for r in samples if r.get("label") == "recheck")
                        link = child["receipt"]["parent"]
                        if change == "other":
                            link["prior_check"] = "1"*64
                        if change == "original":
                            link["regrade"]["original"]["baseline"] = "0"*64
                        if change == "wrong_branch":
                            link["branch"] = 1
                        if change == "drop":
                            samples.remove(child)
                        if change == "reused":
                            child["receipt"]["task"] = link["task"]
                        if change == "sequence":
                            samples[1], samples[2] = samples[2], samples[1]
                        if change == "green":
                            child["receipt"]["status"] = "verified"
                        log.write_text("".join(json.dumps(r)+"\n" for r in samples))
                        with self.assertRaises(ValueError):
                            lab.audit(log)


if __name__ == "__main__":
    unittest.main()

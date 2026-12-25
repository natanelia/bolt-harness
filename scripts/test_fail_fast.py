"""Reject optimistic labels, shortened histories or changed grades without running a VM."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import check_fail_fast as lab


class FailFastAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path(__file__).resolve().parents[1] / "evidence/development/fail-fast.jsonl"
        with cls.data.open() as f:
            cls.samples = list(map(json.loads, f))
        cls.rows = {r["case"]: r for r in cls.samples if r.get("arm") == "fast" and r["language"] == "python"}

    def test_scope_and_cost(self):
        summary = lab.audit(self.data)
        self.assertEqual((summary["complete"], summary["attempts"], len(summary["pairs"])), (True, 20, 10))
        for pair in summary["pairs"]:
            full, fast = pair["full_fast_starts"]
            self.assertEqual(full == fast, pair["case"] == "cross")

    def test_omitted_tests_cannot_be_renamed_counted_or_hidden(self):
        for field, value in [("not_run", []), ("not_run", ["wrong"]), ("passed", 2),
                             ("skips", 2), ("failures", []), ("total", 1)]:
            with self.subTest(field=field):
                damaged = copy.deepcopy(self.rows["repair"])
                damaged["grades"][1][field] = value
                with self.assertRaisesRegex(ValueError, "Wrong grade"):
                    lab.validate(damaged)

    def test_missing_file_gets_no_evidence(self):
        for changes in [dict(state="supported"), dict(evidence_refs=["made-up"])]:
            r = copy.deepcopy(self.rows["guard"])
            obligation = next(e["data"] for e in r["trace"]
                              if e.get("operation") == "obligation" and e["data"]["id"] == "candidate.3")
            obligation.update(changes)
            with self.assertRaisesRegex(ValueError, "evidence state"):
                lab.validate(r)

    def test_lost_recovery_or_omission_rejected(self):
        for change in ("event", "marker", "history", "effect", "guest"):
            with self.subTest(change=change):
                r = copy.deepcopy(self.rows["guard"])
                events = r["replay"]["events"]
                if change == "event":
                    events.pop()
                if change == "marker":
                    next(e for e in events if e["kind"] == "check" and "stopped_after" in e).pop("stopped_after")
                if change == "history":
                    r["history"][0].pop("stopped_after")
                if change == "effect":
                    next(e for e in events if e["kind"] == "settled")["effect"] = "unrelated"
                if change == "guest":
                    next(e for e in events if e["kind"] == "guest_member")["index"] = 3
                with self.assertRaises(ValueError):
                    lab.validate(r)

    def test_short_data_is_only_progress_and_grades_must_bind_to_the_parent(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "capture.jsonl"
            samples = copy.deepcopy(self.samples[:4])

            def write():
                log.write_text("".join(json.dumps(r)+"\n" for r in samples))

            write()
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                lab.audit(log)
            self.assertFalse(lab.audit(log, progress=True)["complete"])
            swapped = samples[2]["receipt"]["parent"]
            swapped["prior_check"] = samples[1]["history"][0]["check_digest"]
            samples[2]["trace"][-1]["receipt"]["parent"] = swapped
            write()
            with self.assertRaisesRegex(ValueError, "Regrade"):
                lab.audit(log, progress=True)


if __name__ == "__main__":
    unittest.main()

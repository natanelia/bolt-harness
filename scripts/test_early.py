"""The release controls should reject misleading omissions even on offline replay."""
import copy
import json
from pathlib import Path
import unittest

import check_early as experiment


class EarlyRejection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path(__file__).resolve().parents[1]/"evidence/development/early-rejection.jsonl"
        with cls.data.open() as stream:
            cls.rows = {r["case"]: r for r in map(json.loads, stream)
                        if r.get("arm") == "current" and r["language"] == "python"}

    def test_results_replay_without_reopening_the_project(self):
        experiment.audit(self.data)

    def test_missing_check_cannot_be_reported_as_passed(self):
        claim = copy.deepcopy(self.rows["repair"])
        claim["grades"][1]["passed"] += 3
        claim["grades"][1].pop("not_run")
        with self.assertRaisesRegex(ValueError, "Wrong witness"):
            experiment.validate(claim)

    def test_unrun_function_cannot_inherit_a_count_digest(self):
        claim = copy.deepcopy(self.rows["repeat"])
        entry = next(e["data"] for e in claim["trace"]
                     if e.get("operation") == "obligation" and e["data"]["id"] == "candidate.1")
        entry["evidence_refs"] = [claim["grades"][-1]["observed_digest"]]
        with self.assertRaisesRegex(ValueError, "Obligations"):
            experiment.validate(claim)

    def test_extra_or_missing_guest_is_not_an_optimization(self):
        for case in ("stale", "extend"):
            claim = copy.deepcopy(self.rows[case])
            claim["receipt"]["usage"]["guest_attempts"] = 1
            with self.assertRaisesRegex(ValueError, "dispatch count"):
                experiment.validate(claim)

    def test_early_failure_keeps_the_candidate_revision(self):
        claim = copy.deepcopy(self.rows["repair"])
        claim["history"].reverse()
        with self.assertRaisesRegex(ValueError, "exact private"):
            experiment.validate(claim)

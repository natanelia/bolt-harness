"""Recompute memory metrics and ensure a partial paced run cannot pass."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import check_churn as churn


PRIOR = Path(__file__).resolve().parents[1]/"evidence/development/churn.jsonl"


class ChurnAudit(unittest.TestCase):
    def test_two_bursts(self):
        proof = churn.audit(PRIOR)
        self.assertTrue(proof["complete"])
        self.assertEqual([s["sessions"] for s in proof["samples"]], [1, 10])
        for sample in proof["samples"]:
            self.assertEqual(sample["rounds"], 100)
            self.assertEqual(sample["largest_prompt_growth_kib"], 72)
            self.assertEqual(sample["max_fd_delta"], 0)
        with self.assertRaises(ValueError):
            churn.audit(PRIOR, Path(__file__))

    def test_paced_prefix_and_drift_controls(self):
        # Use independent terminal samples as data, assign synthetic timestamps.
        rows = list(map(json.loads, PRIOR.read_bytes().splitlines()))
        header, opening, *prompts, summary = [rows[0], *rows[103:]]
        header.update(script=churn.PACED, interval_ms=5_000)
        for row in prompts:
            row["at_ns"] = row["round"] * 5_000_000_000
        summary.update(duration_ns=prompts[-1]["at_ns"]+prompts[-1]["elapsed_ns"]+1)
        complete = [header, opening, *prompts, summary]
        with TemporaryDirectory() as name:
            path = Path(name)/"fixture.jsonl"

            def observe(values, progress=False):
                path.write_text("".join(json.dumps(v)+"\n" for v in values))
                return churn.audit(path, progress=progress)

            self.assertTrue(observe(complete)["complete"])
            self.assertFalse(observe(complete[:-1], True)["complete"])
            self.assertEqual(observe(complete[:9], True)["samples"][0]["rounds"], 7)
            with self.assertRaises(ValueError):
                observe(complete[:-1])
            with self.assertRaises(ValueError):
                observe([*complete, summary])
            for index, field, value in [(2, "at_ns", 0), (3, "round", 1), (7, "processes", []),
                                        (1, "source", "0" * 64), (-1, "max_fd_delta", 9),
                                        (-1, "duration_ns", 1), (-1, "pss_last_kib", 1)]:
                with self.subTest(field=field), self.assertRaises(ValueError):
                    altered = deepcopy(complete)
                    altered[index][field] = value
                    observe(altered, True)

    def test_complete_coverage_of_three_distinct_pages(self):
        rows = list(map(json.loads, PRIOR.read_bytes().splitlines()))
        header, opening, *prompts, summary = [rows[0], *rows[103:]]
        header.update(script=churn.PAGED, pages=3, interval_ms=5000)
        digests = [s*64 for s in "abc"]
        opening["reply"] = digests
        for row in prompts:
            row.update(at_ns=row["round"]*5_000_000_000, reply=digests)
        summary.update(duration_ns=prompts[-1]["at_ns"]+prompts[-1]["elapsed_ns"]+1)
        complete = [header, opening, *prompts, summary]
        with TemporaryDirectory() as name:
            path = Path(name)/"fixture.jsonl"
            def observe(rows):
                path.write_text("".join(json.dumps(v)+"\n" for v in rows))
                return churn.audit(path)
            self.assertEqual(observe(complete)["samples"][0]["total_pages"], 3000)
            for i, field, value in ((0,"pages",1),(0,"pages",2),(1,"reply",digests[:2]),
                                    (1,"reply",[digests[0]]*3),(3,"reply",digests[::-1])):
                altered = deepcopy(complete)
                altered[i][field] = value
                with self.assertRaises(ValueError):
                    observe(altered)

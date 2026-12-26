"""Reject missing, inconsistent and misattributed measurements in the ELF layout trial."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import bench_layout as layout
import bench_layout_guest as guests

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "development" / "layout"


class Layout(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / "engine.jsonl"

    def check(self, source):
        with contextlib.redirect_stdout(io.StringIO()):
            return layout.audit(source)

    def test_complete_pairs(self):
        samples = self.check(self.path)
        for arm in layout.ARMS:
            self.assertEqual([r["cycle"] for r in samples[arm]], list(range(1, 101)))
        builds = {}
        for arm, revision in zip(layout.ARMS, ("17821ce", "00b09f3"), strict=True):
            lines = (ROOT.parent / "engine" / (revision + ".jsonl")).read_bytes().splitlines()
            builds[arm] = json.loads(lines[1])["sha256"]
        with self.path.open("rb") as src:
            self.assertEqual(json.loads(next(src))["binaries"], builds)

    def test_rollup_boundaries_around_a_page_fault(self):
        # First read and final read differ by 72 KiB. The mappings can be
        # observed at either boundary, or between them.
        x = dict(initial_pss=4172, Pss=4244, Pss_Anon=640, Pss_File=3604, Pss_Shmem=0,
                 Rss=4252, text=3042, data=510, other=620)
        self.assertFalse(layout.consistent(x, False))
        for faulted in (0, 32, 72):
            self.assertTrue(layout.consistent(dict(x, text=x["text"] + faulted), True))
        self.assertFalse(layout.consistent(dict(x, text=3200), True))
        self.assertFalse(layout.consistent(dict(x, initial_pss=None), True))
        self.assertFalse(layout.consistent(dict(x, Pss_Anon=636), True))

    def test_independent_guest_observations(self):
        path = ROOT / "guest-engine.jsonl"
        with contextlib.redirect_stdout(io.StringIO()):
            cases = guests.audit(path)
        with path.open("rb") as first, self.path.open("rb") as second:
            self.assertEqual(json.loads(next(first))["binaries"], json.loads(next(second))["binaries"])
        for arm in layout.ARMS:
            self.assertEqual(len(cases[arm]), 3)

    def test_reject_incomplete_guest_checks(self):
        for change in ("repeat", "timestamp", "inventory", "observation", "drop", "status"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                rows = list(map(json.loads, (ROOT / "guest-engine.jsonl").read_bytes().splitlines()))
                sample = rows[2]
                if change == "repeat":
                    sample["result"]["task"] = rows[1]["result"]["task"]
                elif change == "timestamp":
                    sample["readings"][1]["elapsed_ms"] = sample["readings"][0]["elapsed_ms"]
                elif change == "inventory":
                    sample["result"]["checks"] = 1
                elif change == "observation":
                    sample["result"]["observable"].reverse()
                elif change == "drop":
                    sample["readings"] = []
                elif change == "status":
                    sample["result"]["status"] = "partial"
                out = Path(temp) / "guest.jsonl"
                out.write_text("".join(json.dumps(r) + "\n" for r in rows))
                with self.assertRaises(ValueError):
                    guests.audit(out)

    def test_reject_inconsistent_evidence(self):
        for change in ("duplicate", "missing", "identity", "reference", "bounds", "decision",
                       "mapping", "rss", "footer", "trailing"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                rows = list(map(json.loads, self.path.read_bytes().splitlines()))
                sample = rows[3]
                if change == "duplicate":
                    sample["task"] = rows[1]["task"]
                elif change == "missing":
                    del rows[2]
                elif change == "identity":
                    sample["checker"] = "a" * 64
                elif change == "reference":
                    sample["ref"]["revision"] = "a" * 64
                elif change == "bounds":
                    for row in rows[1:-1]:
                        row["ref"]["from"] += 1
                elif change == "decision":
                    sample["decisions"] = 1
                elif change == "mapping":
                    sample["ready"]["text"] += 1024
                elif change == "rss":
                    sample["cited"]["Rss"] = sample["cited"]["Pss"] - 1
                elif change == "footer":
                    rows[-1] = {}
                elif change == "trailing":
                    rows.append({})
                out = Path(temp) / "result.jsonl"
                out.write_text("".join(json.dumps(r) + "\n" for r in rows))
                with self.assertRaises(ValueError):
                    self.check(out)


if __name__ == "__main__":
    unittest.main()

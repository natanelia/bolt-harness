"""Reject missing, inconsistent and misattributed measurements in the ELF layout trial."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import bench_layout as layout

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

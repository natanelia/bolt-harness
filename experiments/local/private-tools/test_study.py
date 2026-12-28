"""The shorter format cannot grant access, change an opening or skip an independent grade."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import study


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = HERE / "transfer-script.jsonl"
        cls.report, cls.rows = study.audit(cls.path)
        cls.initial = study.preflight(cls.path)
        cls.source = study.base.load_script(study.LAB / "scripted.jsonl")[1]

    def test_all_scripted_shapes(self):
        for name, count in dict(attempted=8, lost=0, delivered=8, downgrades=8, compact=20,
                                cited_answers=4, private_deliveries=4, decisions=20).items():
            self.assertEqual(self.report[name], count)
        self.assertEqual(self.report["statuses"], dict(answered=4, partial=4))
        self.assertLess(self.report["presented_bytes"], self.report["controller_bytes"])
        self.assertEqual(len(self.initial[1]), 8)
        self.assertEqual(self.report["decode_calls"], 0)

    def test_missing_context_permission_or_fresh_evidence(self):
        for key in ("originals", "downgrade"):
            row = dict(self.rows[0], **{key: False})
            with self.assertRaises(study.InvalidMethod):
                study.grade(row, row["case"], "scripted", self.source[row["case"]], None)
        for key in ("bytes", "messages", "grammar"):
            row = deepcopy(self.rows[0])
            row["steps"][0]["controller"][key] = 1726 if key == "bytes" else "a" * 64
            with self.assertRaises(study.InvalidMethod):
                study.grade(row, row["case"], "scripted", self.source[row["case"]], None)
        for field in ("controller", "expected"):
            row = deepcopy(self.rows[0])
            step = row["steps"][0]
            step["offered"] = step["expected"]
            step[field] = dict(step["controller"], grammar="0"*64)
            with self.assertRaises(study.InvalidMethod):
                study.grade(row, row["case"], "scripted", self.source[row["case"]], None)

    def test_transfer_still_includes_the_lost_attempt_and_all_dropped_decisions(self):
        result, rows = study.audit(HERE / "transfer-native.jsonl", *self.initial)
        self.assertEqual(result["lost"], 1)
        self.assertEqual(result["attempted"], 8)
        self.assertEqual(result["outcomes"]["07"], "lost")
        self.assertEqual({n for n, grade in result["outcomes"].items() if grade == "delivered"}, {"01", "03"})
        self.assertEqual(result["private_edits"], 0)
        self.assertEqual(result["withheld"], 3)
        self.assertEqual(result["decode_reports"], 14)
        self.assertEqual(result["reported_turns"], 11)
        self.assertEqual(result["downgrades"], 7)
        row = deepcopy(next(r for r in rows if r["case"] == "01"))
        step = row["steps"][0]
        step["offered"] = step["controller"]
        name = row["case"]
        with self.assertRaises(study.InvalidMethod):
            study.grade(row, name, "candidate", self.source[name], self.initial[1][name])

    def test_short_or_reordered_or_duplicated_capture_fails(self):
        lines = self.path.read_bytes().splitlines(keepends=True)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "replay"
            for parts in (lines[:-1], lines + lines[:1], [lines[0], lines[2], *lines[2:]],
                          [lines[0], lines[2], lines[1], *lines[3:]]):
                output.write_bytes(b"".join(parts))
                with self.assertRaises(study.InvalidMethod):
                    study.audit(output)


if __name__ == "__main__":
    unittest.main()

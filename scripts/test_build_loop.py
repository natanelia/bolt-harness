"""Negative controls for the isolated Cargo developer loop."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

import bench_build as lab

AREA = Path(__file__).resolve().parents[1]/"evidence/development/build"


class EditBuild(unittest.TestCase):
    def test_verify_the_backend_on_the_program_not_a_dependency(self):
        live = "Running rustc --crate-name bh -Z codegen-backend=cranelift --test"
        lab.confirm_backend(live, "cranelift", "edit")
        lab.confirm_backend("", "cranelift", "unchanged")
        for bad in ("", live+"\n"+live, live.replace("name bh", "name helper"),
                    live.replace("cranelift", "llvm"), live.replace("cranelift", "cranelift-custom")):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                lab.confirm_backend(bad, "cranelift", "initial")
        with self.assertRaises(ValueError):
            lab.confirm_backend(live, "cranelift", "unchanged")

    def test_stock_and_session_have_identical_edits(self):
        with contextlib.redirect_stdout(io.StringIO()):
            h, rows = lab.audit(AREA/"stable.jsonl")
        self.assertEqual(h["arms"], ["lean", "session", "stock", "lines"])
        self.assertEqual(h["count"], 5)
        for row in rows:
            self.assertEqual(row["debug"], {"lean": 0, "session": 0, "stock": 2,
                                             "lines": "line-tables-only"}[row["arm"]])
            if row["phase"] == "edit":
                self.assertEqual(row["compiled"], 1)
                self.assertEqual(row["dependencies"], 0)

    def test_reject_stale_success_and_different_builds(self):
        sample = list(map(json.loads, (AREA/"stable.jsonl").read_text().splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)/"log"
            for change in ("missing", "stale", "unchanged", "wrong_edit", "reused_edit",
                           "unchecked", "name", "dependencies", "size", "time", "release", "settings"):
                rows = copy.deepcopy(sample)
                h, first, final = rows[0], rows[1], rows[-2]
                if change == "missing":
                    rows.pop(-2)
                if change == "stale":
                    final["fresh"] = True
                if change == "unchanged":
                    rows[5]["compiled"] = 1
                if change == "wrong_edit":
                    final["fingerprint"] = "0"*64
                if change == "reused_edit":
                    for r in rows[-5:-1]:
                        r["fingerprint"] = first["fingerprint"]
                if change == "unchecked":
                    final["verified"] = False
                if change == "name":
                    final["test"] = "other"
                if change == "dependencies":
                    final["dependencies"] = 1
                if change == "size":
                    final["executable_bytes"] = final["target_bytes"]+1
                if change == "time":
                    final["wall_ns"] = -1
                if change == "release":
                    final["debug_assertions"] = False
                if change == "settings":
                    h["overrides"]["session"]["CARGO_INCREMENTAL"] = "1"
                trial.write_text("".join(json.dumps(r)+"\n" for r in rows))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    lab.audit(trial)


if __name__ == "__main__":
    unittest.main()

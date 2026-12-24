"""Replay public checks and reject incomplete or inconsistent saved evidence."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import check_regrade as demo

ROOT = demo.ROOT / "evidence/development/regrade"


class Recheck(unittest.TestCase):
    def test_all(self):
        with contextlib.redirect_stdout(io.StringIO()):
            for name in demo.CASES:
                demo.verify(ROOT / name, name)

    def test_wrong_retained_attempt_or_missing_source(self):
        for key, bad in (("revision", "1"*64), ("check_digest", None), ("index", 2)):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "copy"
                shutil.copytree(ROOT / "python", folder)
                path = folder / "revisions.jsonl"
                rows = demo.terminal(path.read_bytes())
                rows[-1]["result"]["revisions"][0][key] = bad
                path.write_text("".join(json.dumps(row)+"\n" for row in rows))
                with self.assertRaises(ValueError):
                    demo.verify(folder, "python")

    def test_cannot_hide_a_changed_parent(self):
        for key in ("journal_after", "original", "expanded", "same_checkout"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "copy"
                shutil.copytree(ROOT / "javascript", folder)
                path = folder / "inputs.json"
                meta = json.loads(path.read_bytes())
                meta[key] = None
                path.write_text(json.dumps(meta))
                with self.assertRaises(ValueError):
                    demo.verify(folder, "javascript")


if __name__ == "__main__":
    unittest.main()

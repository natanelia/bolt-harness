"""Guard the nightly diagnostic and the committed stable builds."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import bench_build as builds
import bench_compiler as rustc
from package import ROOT, sha

AREA = ROOT/"evidence/development/build"


class Passes(unittest.TestCase):
    def test_stable_reference(self):
        with contextlib.redirect_stdout(io.StringIO()):
            for name, action, count, leaf in [
                ("unit-profiles", "unit", 5, builds.CORE),
                ("test-profiles", "test", 5, builds.CORE),
                ("controller-check-before", "check", 5, builds.CONTROLLER),
                ("release", "build", 1, builds.CONTROLLER),
            ]:
                h, _ = builds.audit(AREA/f"{name}.jsonl")
                self.assertEqual((h["count"], h["leaf"], h["action"]), (count, leaf, action))
                if name == "release":
                    self.assertEqual(h["arms"], ["release"])

    def test_incomplete_or_duplicated_diagnostic_is_not_an_edit(self):
        path = AREA/"diagnostics.jsonl"
        with contextlib.redirect_stdout(io.StringIO()):
            h, rows = rustc.audit(path)
            self.assertEqual(h["driver"], sha(Path(rustc.__file__).read_bytes()))
            self.assertEqual(h["edits"], 5)
            self.assertEqual(h["workers"], 4)
        self.assertEqual(len(rows), 12)
        with tempfile.TemporaryDirectory() as temp:
            trial = Path(temp)/"trial"
            for key in ("missing", "repeat", "time", "source", "workers", "version"):
                records = list(map(json.loads, path.read_bytes().splitlines()))
                last = records[-2]
                if key == "missing":
                    last["passes"].pop()
                if key == "repeat":
                    last["passes"].append(last["passes"][-1])
                if key == "time":
                    last["wall_ns"] = 1
                if key == "source":
                    last["fingerprint"] = records[1]["fingerprint"]
                if key == "workers":
                    records[0]["flags"][1] = records[0]["flags"][0]
                if key == "version":
                    last["version"] = "bh other"
                trial.write_text("".join(json.dumps(r)+"\n" for r in records))
                with self.subTest(case=key), self.assertRaises(ValueError):
                    rustc.audit(trial)


if __name__ == "__main__":
    unittest.main()

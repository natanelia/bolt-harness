"""Test the paired model evidence and archived terminal observations offline."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "PathCompletion.report.json"
LAB = HERE.parents[1] / "experiments/terminal/path-menu"


def audit(*args):
    return subprocess.run([sys.executable, "-ISB", str(HERE / "verify_completion.py"), "--audit", *args],
                          env={"LANG": "C.UTF-8", "PATH": ""}, capture_output=True, text=True, timeout=15)


class Completion(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / REPORT.name

    def test_complete_pair(self):
        result = audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(REPORT.read_bytes())
        self.assertEqual(data["cases"], 7 * 6 + 2 * 2 + 7 + 9 + 2 * 8 + 5)
        self.assertEqual(set(data["engines"]), {"tlc", "tla-ts"})
        for row in data["engines"].values():
            self.assertEqual((row["generated"], row["distinct"], row["depth"]), (1061, 880, 12))
            self.assertEqual(len(row["mutants"]), 30)
            self.assertEqual(len({m["violated"] for m in row["mutants"].values()}), 12)
            self.assertEqual(len(row["witnesses"]), 12)
            for group in ("before", "fixed"):
                self.assertEqual({key.removeprefix(group) for key in row[group]},
                                 {"Handoff", "Batch", "TinyWait", "TinyShown"})

    def test_altered_proofs_fail_even_if_both_engines_match(self):
        for field in ("model", "experiment", "engine", "graph", "mutation", "witness", "pair"):
            with self.subTest(field=field):
                data = json.loads(REPORT.read_bytes())
                if field == "model":
                    del data["inputs"]["formal/path-completion/PathCompletion.tla"]
                elif field == "experiment":
                    del data["inputs"]["experiments/terminal/path-menu/resize-before.json"]
                elif field == "engine":
                    del data["engines"]["tlc"]
                for row in data["engines"].values():
                    if field == "graph":
                        row["depth"] = float(row["depth"])
                    elif field == "mutation":
                        row["mutants"]["join_thread"]["steps"] += 1
                    elif field == "witness":
                        del row["witnesses"]["Late"]
                    elif field == "pair":
                        row["fixed"]["fixedTinyShown"] = row["before"]["beforeTinyShown"]
                self.path.write_text(json.dumps(data))
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Incomplete or inconsistent", result.stderr)

    def test_pin_each_implementation(self):
        pins = json.loads(REPORT.read_bytes())["implementations"]
        self.assertEqual({h[:7] for h in pins}, {"4c62d9b", "6392dce", "e1cbe25", "fdd4308"})
        for rev in pins:
            with self.subTest(revision=rev):
                data = json.loads(REPORT.read_bytes())
                data["implementations"][rev]["src/chat/completion.rs"] = "0" * 64
                self.path.write_text(json.dumps(data))
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Implementation or fixture pins differ", result.stderr)

    def test_duplicate_keys_and_oversize_fail(self):
        raw = REPORT.read_bytes()
        for prefix, message in ((b'{"cases":83,', "Duplicate field"), (b'{' + b' ' * 262144, "Oversized")):
            with self.subTest(reason=message):
                self.path.write_bytes(prefix + raw[1:])
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_audit_cannot_record_or_select_a_subcase(self):
        for option, arg in (("--record", self.path), ("--replay", "graph")):
            with self.subTest(option=option):
                result = audit(REPORT, option, arg)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Audit only reads", result.stderr)
                self.assertFalse(self.path.exists())

    def pair(self, experiment):
        digest = sha256((LAB / (experiment + ".py")).read_bytes()).hexdigest()
        before, after = (json.loads((LAB / f"{experiment}-{name}.json").read_bytes())
                         for name in ("before", "after"))
        self.assertNotEqual(before["binary"], after["binary"])
        for obs in before, after:
            self.assertEqual(obs["experiment"], digest)
            self.assertIs(obs["inference"], False)
            self.assertEqual(obs["model_calls"], 0)
        return before, after

    def test_retry_during_delayed_exit(self):
        for old, obs in zip((True, False), self.pair("handoff"), strict=True):
            self.assertIs(obs["busy"], old)
            self.assertEqual(obs["delay_ms"], 3000)
            self.assertLess(0, obs["elapsed_ns"])
            self.assertLess(obs["elapsed_ns"], obs["delay_ms"] * 1_000_000)

    def test_tiny_terminal_and_separate_permission_check(self):
        before, after = self.pair("resize")
        for old, obs in zip((True, False), (before, after), strict=True):
            self.assertEqual(obs["cases"], [
                dict(columns=cols, rows=rows, key=key, submitted=old and key == "enter",
                     draft_preserved=not old or key == "tab")
                for rows, cols in ((5, 114), (28, 21)) for key in ("enter", "tab")])
        run = json.loads((LAB / "queued-boundary.json").read_bytes())
        self.assertEqual(run["binary"], after["binary"])
        self.assertEqual(run["widths"], [40, 80, 114])
        self.assertEqual((run["suggestion_source_opens"], run["after_revocation"]), (0, 0))
        self.assertEqual((run["previews"], run["requests"]), (3, 1))
        self.assertIs(run["inference"], False)


if __name__ == "__main__":
    unittest.main()

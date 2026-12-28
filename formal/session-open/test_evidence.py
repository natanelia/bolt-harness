"""Audit the session report without Git, Java, a model, or a JavaScript runtime."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "SessionOpen.report.json"


def audit(*args):
    return subprocess.run([sys.executable, "-ISB", str(HERE / "verify_session.py"), "--audit", *args],
                          env={"LANG": "C.UTF-8", "PATH": ""}, capture_output=True, text=True, timeout=15)


class Sessions(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / REPORT.name

    def test_complete_pair(self):
        result = audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(REPORT.read_bytes())
        self.assertEqual(data["cases"], 24 + 8 + 4 + 22 + 34 + 14 + 4)
        self.assertEqual(set(data["engines"]), {"tlc", "tla-ts"})
        for row in data["engines"].values():
            self.assertEqual(row["distinct"], 8 * data["cases"])
            self.assertEqual(row["generated"] - row["distinct"], data["cases"])
            self.assertEqual(row["depth"], 8)
            self.assertEqual(len(row["mutants"]), 39)
            self.assertEqual(len(row["witnesses"]), 10)
            for group in ("before", "fixed"):
                self.assertEqual({key.removeprefix(group) for key in row[group]},
                                 {"LatePolicy", "RootReplacement", "FailedConfirmation", "Detached", "EmptyFile"})

    def test_altered_proofs_fail_even_if_both_engines_match(self):
        for field in ("inputs", "engine", "graph", "mutation", "witness", "pair"):
            with self.subTest(field=field):
                data = json.loads(REPORT.read_bytes())
                if field == "inputs":
                    del data["inputs"]["formal/session-open/SessionOpen.tla"]
                elif field == "engine":
                    del data["engines"]["tlc"]
                for row in data["engines"].values():
                    if field == "graph":
                        row["depth"] = float(row["depth"])
                    elif field == "mutation":
                        row["mutants"]["sort_again"]["steps"] += 1
                    elif field == "witness":
                        del row["witnesses"]["Fresh"]
                    elif field == "pair":
                        row["fixed"]["fixedEmptyFile"] = row["before"]["beforeEmptyFile"]
                self.path.write_text(json.dumps(data))
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Incomplete or inconsistent", result.stderr)

    def test_pin_both_implementations(self):
        for revision in json.loads(REPORT.read_bytes())["implementations"]:
            with self.subTest(revision=revision):
                data = json.loads(REPORT.read_bytes())
                data["implementations"][revision]["src/chat/checkpoint.rs"] = "0" * 64
                self.path.write_text(json.dumps(data))
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Implementation or fixture pins differ", result.stderr)

    def test_duplicate_keys_and_oversize_fail(self):
        raw = REPORT.read_bytes()
        for prefix, message in ((b'{"cases":110,', "Duplicate field"), (b'{' + b' ' * 262144, "Oversized")):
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


if __name__ == "__main__":
    unittest.main()

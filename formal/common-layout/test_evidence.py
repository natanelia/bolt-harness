"""Read saved evidence and reject altered claims without launching a model checker."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "CommonLayout.report.json"


def audit(*args):
    return subprocess.run([sys.executable, "-ISB", str(HERE / "verify_layout.py"), "--audit", *args],
                          capture_output=True, text=True, timeout=15)


class CommonLayout(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / REPORT.name

    def test_two_engines_cover_every_choice(self):
        result = audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(REPORT.read_bytes())
        self.assertEqual(data["scenarios"], 96 + 16 + 20 + 8 + 2 + 2 + 5 + 3 + 24)
        self.assertEqual(set(data["engines"]), {"tlc", "tla-ts"})
        for item in data["engines"].values():
            self.assertEqual(item["distinct"], 2 + 5 * data["scenarios"])
            self.assertEqual(item["generated"] - item["distinct"], data["scenarios"])
            self.assertEqual(item["depth"], 7)
            self.assertEqual(len(item["mutations"]), 36)
            self.assertEqual(len(item["witnesses"]), 18)

    def test_consistent_but_changed_results_are_rejected(self):
        for field in ("revision", "command", "scenarios", "depth", "trace", "rule", "witness", "engine"):
            with self.subTest(field=field):
                data = json.loads(REPORT.read_bytes())
                if field == "revision":
                    data["revision"] = "0" * 40
                elif field == "command":
                    del data["inputs"]["src/sandbox/layout.rs"]
                elif field == "scenarios":
                    data["scenarios"] -= 1
                elif field == "engine":
                    del data["engines"]["tlc"]
                for row in data["engines"].values():
                    if field == "depth":
                        row["depth"] = float(row["depth"])
                    elif field == "trace":
                        row["mutations"]["cwd_sets_root"]["steps"] += 1
                    elif field == "rule":
                        row["mutations"]["ticket_letter_only"]["violated"] = "Fresh"
                    elif field == "witness":
                        del row["witnesses"]["Both"]
                self.path.write_text(json.dumps(data), encoding="utf-8")
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Incomplete or inconsistent", result.stderr)

    def test_duplicate_fields_and_oversized_reports_are_rejected(self):
        raw = REPORT.read_bytes()
        for prefix, message in ((b'{"revision":0,', "Duplicate field"), (b'{' + b' ' * 262144, "Oversized")):
            with self.subTest(reason=message):
                self.path.write_bytes(prefix + raw[1:])
                result = audit(self.path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_audit_cannot_create_evidence_or_select_a_subcase(self):
        for option, arg in (("--record", self.path), ("--replay", "graph")):
            with self.subTest(option=option):
                result = audit(REPORT, option, arg)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Audit only reads", result.stderr)
                self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()

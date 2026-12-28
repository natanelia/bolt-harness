"""Reject changes to the source bindings or the shared checker results."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "ObservedFolder.report.json"


def audit(path):
    return subprocess.run([sys.executable, "-ISB", str(HERE / "check_observed.py"), "--audit", str(path)],
                          capture_output=True, text=True, timeout=15)


class Evidence(unittest.TestCase):
    def test_report(self):
        result = audit(REPORT)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reject_tampering_even_if_engines_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / REPORT.name
            for field in ("source", "engine", "graph", "mutation", "witness"):
                with self.subTest(field=field):
                    value = json.loads(REPORT.read_bytes())
                    if field == "source":
                        del value["inputs"]["src/source/scan/activity.rs"]
                    for row in value["engines"].values():
                        if field == "engine":
                            row["version"] = "unknown"
                        if field == "graph":
                            row["distinct"] -= 1
                        if field == "mutation":
                            row["mutations"]["quiet_overflow"]["steps"] -= 1
                        if field == "witness":
                            del row["witnesses"]["MissedWrite"]
                    path.write_text(json.dumps(value))
                    result = audit(path)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("Incomplete or inconsistent activity evidence", result.stderr)


if __name__ == "__main__":
    unittest.main()

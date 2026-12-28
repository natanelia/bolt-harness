"""Check the report validator offline, including corruptions shared by both engines."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "Folder.report.json"


def audit(path):
    return subprocess.run([sys.executable, "-ISB", str(HERE / "check_folder.py"), "--audit", str(path)],
                          capture_output=True, text=True, timeout=15)


class Evidence(unittest.TestCase):
    def test_complete(self):
        result = audit(REPORT)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reject_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / REPORT.name
            for field in ("files", "version", "graph", "control", "witness", "duplicate"):
                with self.subTest(field=field):
                    data = json.loads(REPORT.read_bytes())
                    if field == "files":
                        del data["inputs"]["src/source/scan/folder.rs"]
                    for row in data["engines"].values():
                        if field == "version":
                            row["version"] = "unknown"
                        if field == "graph":
                            row["depth"] -= 1
                        if field == "control":
                            row["mutations"]["ignore_grant"]["steps"] += 1
                        if field == "witness":
                            del row["witnesses"]["MixedReads"]
                    body = json.dumps(data)
                    if field == "duplicate":
                        body = '{"engines": {}, ' + body[1:]
                    path.write_text(body)
                    result = audit(path)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("Duplicate field in model report" if field == "duplicate"
                                  else "Incomplete or inconsistent folder evidence", result.stderr)


if __name__ == "__main__":
    unittest.main()

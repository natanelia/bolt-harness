"""Exercise the sibling report audit without starting either checker."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPORT = HERE / "Sibling.report.json"


def audit(path):
    return subprocess.run([sys.executable, "-ISB", str(HERE / "check_sibling.py"), "--audit", str(path)],
                          capture_output=True, text=True, timeout=15)


class Evidence(unittest.TestCase):
    def test_record(self):
        result = audit(REPORT)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reject_corruption_even_when_engines_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / REPORT.name
            for field in ("inputs", "distinct", "mutations", "witnesses"):
                with self.subTest(field=field):
                    data = json.loads(REPORT.read_bytes())
                    if field == "inputs":
                        del data["inputs"]["src/sandbox/layout.rs"]
                    for row in data["engines"].values():
                        if field == "distinct":
                            row["distinct"] -= 1
                        elif field == "mutations":
                            row["mutations"]["prefer_alias"]["steps"] -= 1
                        elif field == "witnesses":
                            del row["witnesses"]["BothEdits"]
                    path.write_text(json.dumps(data))
                    result = audit(path)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("Incomplete or inconsistent sibling evidence", result.stderr)


if __name__ == "__main__":
    unittest.main()

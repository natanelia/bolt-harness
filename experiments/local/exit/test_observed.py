import json
import io
from contextlib import redirect_stderr
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observed as probe


class Behavior(unittest.TestCase):
    def test_distinguish_late_output_without_printing_text(self):
        data = b"private Cancelled\x1b[3A\r\x1b[18C"
        self.assertTrue(probe.markers(data)["editor"])
        self.assertTrue(probe.markers(data + b"private")["editor_anywhere"])
        self.assertFalse(probe.markers(data + b"private")["editor"])
        self.assertNotIn("private", json.dumps(probe.markers(data)))

    def test_late_evidence_cannot_pass(self):
        pending = b"private\x1b[?2004h"
        late = b"Cancelled\x1b[3A\r\x1b[18C"
        ready = ([22], [], [])
        output = io.StringIO()
        with patch.object(probe.termios, "tcgetattr", return_value=(0, 0, 0, 0)), \
             patch.object(probe.select, "select", side_effect=[ready, ([], [], []), ready]), \
             patch.object(probe.os, "read", side_effect=[pending, late]), redirect_stderr(output), \
             self.assertRaisesRegex(AssertionError, "Missing cancelled editor"):
            probe.observed(22, probe.base.READY)
        result = json.loads(output.getvalue())
        self.assertNotIn("private", output.getvalue())
        self.assertFalse(result["original"]["editor"])
        self.assertTrue(result["late"]["cancelled"])
        self.assertTrue(result["late"]["editor"])


if __name__ == "__main__":
    unittest.main()

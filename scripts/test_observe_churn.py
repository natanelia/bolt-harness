"""Acceptance checks must stay unchanged when classifying failed terminal reads."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observe_churn as observer


class ChurnFailure(unittest.TestCase):
    snippet = b"byte 0 to 12288\r\ncontents must stay out of diagnostics"
    answer = (b"local, live, rechecked 42 bytes 0 omitted " + snippet
              + b" next page of this revision\r\nbolt> ")

    def response(self, block):
        with patch.object(observer.driver.os, "write", side_effect=lambda fd, data: len(data)), \
                patch.object(observer.driver, "receive", return_value=block):
            return observer.driver.rounds([(None, 9)], [self.snippet], 42)

    def failed(self, block):
        try:
            self.response(block)
        except ValueError as exc:
            return observer.detail(exc)
        self.fail("Unexpectedly accepted the reply")

    def test_complete(self):
        elapsed, results = self.response(self.answer)
        self.assertGreater(elapsed, 0)
        self.assertEqual(len(results), 1)

    def test_short(self):
        report = self.failed(self.answer.replace(b"42 bytes", b"32 bytes"))
        self.assertEqual(report["page"], 1)
        self.assertFalse(report["reply"]["expected_size"])
        self.assertFalse(report["reply"]["admission"])
        self.assertNotIn("contents must stay", json.dumps(report))

    def test_duplicate(self):
        report = self.failed(self.answer+self.answer)
        self.assertEqual(report["reply"]["expected_excerpt_count"], 2)
        self.assertNotIn("contents must stay", json.dumps(report))

    def test_admission(self):
        report = self.failed(b"This route needs at least 32 MiB of admission capacity.\r\nbolt> ")
        self.assertTrue(report["reply"]["admission"])
        self.assertFalse(report["reply"]["checked"])

    def test_unrelated_message(self):
        self.assertNotIn("reply", observer.detail(ValueError("something else")))


if __name__ == "__main__":
    unittest.main()

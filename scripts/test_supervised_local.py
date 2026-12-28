"""Observer contracts for the optional Linux CPU model checks."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import check_local_supervised as probe


@unittest.skipUnless(sys.platform == "linux", "Requires Linux procfs")
class Observation(unittest.TestCase):
    def test_offset_comes_from_the_model_only(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "data"
            more = root / "other"
            model.write_bytes(b"not a real model")
            more.write_bytes(b"x" * 120)
            proc = Path(f"/proc/{os.getpid()}")
            with model.open("rb") as first, more.open("rb") as other:
                other.seek(90)
                first.seek(2)
                with model.open("rb") as second:
                    second.seek(9)
                    self.assertEqual(probe.position(proc, model), 9)
                self.assertEqual(probe.position(proc, model), 2)
            self.assertEqual(probe.position(proc, model), 0)

    def test_only_retry_observation_of_a_closed_descriptor(self):
        with TemporaryDirectory() as temp:
            proc = Path(temp)
            registry = proc / "fdinfo"
            registry.mkdir()
            lost = FileNotFoundError(2, "missing", str(registry / "8"))
            with patch.object(probe, "watched", side_effect=[lost, {1, 2}]):
                self.assertEqual(probe.snapshot(proc), {1, 2})
            with patch.object(probe, "watched", side_effect=lost) as read, self.assertRaises(FileNotFoundError):
                probe.snapshot(proc)
            self.assertEqual(read.call_count, 5)
            registry.rmdir()
            with patch.object(probe, "watched", side_effect=lost) as read, self.assertRaises(FileNotFoundError):
                probe.snapshot(proc)
            read.assert_called_once()

    def test_cannot_continue_after_lost_verification(self):
        with TemporaryDirectory() as tmp:
            model = Path(tmp) / "sample"
            model.write_bytes(b"x" * 100)
            with patch.object(probe, "position", return_value=100), \
                 patch.object(probe.os, "write") as send, self.assertRaisesRegex(AssertionError, "Missed"):
                probe.interrupt(1, Path(tmp), model, 25)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()

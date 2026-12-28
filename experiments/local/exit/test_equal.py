"""Failed or incomplete observation can never validate a required worker relationship."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import equal


class FileObservation(unittest.TestCase):
    def test_repeat_only_on_entry_churn(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc=Path(tmp)
            registry=proc/"fdinfo"
            registry.mkdir()
            one=FileNotFoundError(2,"vanished",str(registry/"11"))
            with patch.object(equal,"watched",side_effect=[one,{77}]) as read:
                self.assertEqual(equal.live_handles(proc),{77})
                self.assertEqual(read.call_count,2)
            with patch.object(equal,"watched",side_effect=one) as read:
                with self.assertRaises(FileNotFoundError):
                    equal.live_handles(proc)
                self.assertEqual(read.call_count,5)
            other=FileNotFoundError(2,"vanished",str(proc/"maps"))
            with patch.object(equal,"watched",side_effect=other) as read:
                with self.assertRaises(FileNotFoundError):
                    equal.live_handles(proc)
                read.assert_called_once()
            registry.rmdir()
            with patch.object(equal,"watched",side_effect=one) as read:
                with self.assertRaises(FileNotFoundError):
                    equal.live_handles(proc)
                read.assert_called_once()


if __name__ == "__main__":
    unittest.main()

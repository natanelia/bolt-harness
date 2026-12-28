import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import repeat


class Transfer(unittest.TestCase):
    archive = HERE/"followup"

    def test_balanced_labels(self):
        results = repeat.small(self.archive, True)["pooled"]
        for tag in ("release", "trial"):
            self.assertEqual(results[tag]["n"], 800)
            self.assertEqual(results[tag+"_after_rg"]["n"], 280)
        self.assertLess(results["trial"]["peak_kib"], results["release"]["peak_kib"])

    def test_duplicate_and_switch(self):
        with tempfile.TemporaryDirectory() as d:
            directory = Path(d)
            sample = "search-reader-serial-smaller1.jsonl"
            for name in (sample, "search-reader-serial-smaller2.jsonl","search-reader-serial-cross1.jsonl"):
                (directory/name).write_bytes((self.archive/sample).read_bytes())
            with self.assertRaisesRegex(ValueError, "Repeat"):
                repeat.small(directory, False)
            with self.assertRaisesRegex(ValueError, "Arms moved"):
                repeat.small(directory, True)


if __name__ == "__main__":
    unittest.main()

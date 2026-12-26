import json
import unittest
from unittest.mock import patch

import audit_formal9 as suite


class FormalCoverage(unittest.TestCase):
    def test_search_experiments_stay_separate(self):
        result = suite.audit()
        self.assertEqual(result["combined"], dict(models=51, states=17477, mutations=661, witnesses=368))
        self.assertEqual(set(result["research"]), {"LeafWindow", "FrozenSelection"})
        self.assertEqual(set(result["additional"]), {"PackPreview", "TerminalDelivery", "SearchGroup", "ReceiptUpgrade"})

    def test_pair_disagreement_detected_before_counting(self):
        for model, (folder, *_) in suite.CASES.items():
            files = suite.snapshot()
            path = f"experiments/{folder}/report-tlc.json"
            row = json.loads(files[path])
            next(iter(row["mutations"].values()))["steps"] += 1
            files[path] = json.dumps(row).encode()
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, "disagree"):
                suite.pairs(files)

    def test_fixture_or_driver_change_invalidates_results(self):
        for key in ("addons/pack-preview/preview.py", "terminal/delivery/model/verify.py",
                    "search/leaf-window/model/LeafWindow.cfg", "sessions/upgrade/model/ReceiptUpgrade.tla"):
            files = suite.snapshot()
            files["experiments/" + key] += b" "
            with self.subTest(key=key), patch.object(suite, "snapshot", return_value=files), \
                    self.assertRaisesRegex(ValueError, "Changed experiment"):
                suite.audit()


if __name__ == "__main__":
    unittest.main()

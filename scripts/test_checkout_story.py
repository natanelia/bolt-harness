"""Keep checkout arithmetic, sampled outcomes and displayed bytes consistent."""
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import checkout_story as story


class CheckoutStory(unittest.TestCase):
    def setUp(self):
        self.cases = story.load(story.pricing.CONTRACT)["cases"]

    def test_both_patches_are_exactly_the_changed_lines(self):
        for patch_path in (story.pricing.ALTERNATE, story.pricing.DELIVERY):
            lines = patch_path.read_text(encoding="utf-8").splitlines()
            changes = [line for line in lines[3:] if line[0] in "+-"]
            self.assertEqual(unescape(story.changes(patch_path)).splitlines(), changes)

    def test_table_keeps_all_cases_and_escapes_markup(self):
        rows = story.table(self.cases)
        self.assertEqual(rows.count("<tr>"), 18)
        self.assertEqual(rows.count('class="miss"'), 2)
        self.assertIn('class="miss">−27</td><td>0</td>', rows)
        self.assertIn('class="miss">−4,999</td><td>0</td>', rows)
        self.cases[1]["name"] = "<i>one & two</i>"
        text = story.table(self.cases)
        self.assertNotIn("<i>", text)
        self.assertIn("&lt;i&gt;one &amp; two&lt;/i&gt;", text)

    def test_stale_number_and_duplicate_slot_are_refused(self):
        template = "{{LEFT_DIFF}} {{RIGHT_DIFF}} {{TABLE_ROWS}}"
        self.assertIn("shipping", story.content(template, self.cases))
        with self.assertRaises(ValueError):
            story.content(template + " {{LEFT_DIFF}}", self.cases)
        self.cases[3]["after"] += 1
        with self.assertRaisesRegex(ValueError, "billing rule"):
            story.content(template, self.cases)

    def test_saved_page_cannot_drift_from_both_contracts(self):
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "checkout.html"
            with patch.object(story, "PAGE", page):
                story.verify(write=True)
                self.assertEqual(story.PAGE.read_bytes(), (story.ROOT / "website/checkout.html").read_bytes())
                page.write_bytes(page.read_bytes().replace("−4,999".encode(), b"0"))
                with self.assertRaisesRegex(ValueError, "differs from the evidence"):
                    story.verify()


if __name__ == "__main__":
    unittest.main()

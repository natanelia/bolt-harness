"""The reviewed app has to exercise the right permissions, even when updating pins."""
import json
import unittest

import check_downloads11
import check_release12
from download_replay import Review


class DownloadPermissions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = json.loads((check_downloads11.NOTES / "app-install.json").read_bytes())["sandbox"]
        cls.current = dict(cls.old, picker="filled then cleared", denied_names=True,
                           restart="Blocked No source files selected. Use /permissions for this project "
                                   "or /read PATH for one file.")
        cls.review = Review(check_release12, "", "", "")

    def test_previous_record_cannot_stand_in_for_the_picker(self):
        check_downloads11.review.sandbox(self.old)
        self.review.sandbox(self.current)
        with self.assertRaisesRegex(ValueError, "cross-folder"):
            self.review.sandbox(self.old)
        with self.assertRaisesRegex(ValueError, "cross-folder"):
            check_downloads11.review.sandbox(self.current)

    def test_reject_weak_or_incomplete_receipts(self):
        with self.assertRaisesRegex(ValueError, "cross-folder"):
            self.review.sandbox(None)
        for key in self.current:
            with self.subTest(missing=key), self.assertRaisesRegex(ValueError, "cross-folder"):
                self.review.sandbox({k: v for k, v in self.current.items() if k != key})
        for key, value in (("denied_names", 1), ("model_connected", 0), ("picker", "opened"),
                           ("lines", [7, 10]), ("denied", ""), ("restart", self.old["restart"])):
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "cross-folder"):
                self.review.sandbox(dict(self.current, **{key: value}))


if __name__ == "__main__":
    unittest.main()

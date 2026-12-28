"""The trial and control must both draw the current prompt."""
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
import pair


class TestLayout(TestCase):
    def test_same_current_editor_and_preview(self):
        revision = "a" * 64
        cur = pair.expected(revision, pair.RELEASE)
        self.assertEqual(cur[0], pair.welcome.BANNER + pair.driver.READY)
        self.assertIn(b"No task limit", cur[1])
        self.assertEqual(pair.driver.check_start(cur[0], revision), (pair.RELEASE, cur))
        with self.assertRaises(ValueError):
            pair.expected(revision, "5.0.0-alpha.9")
        with self.assertRaises(ValueError):
            pair.driver.check_start(cur[0][:-1], revision)

    def test_fork_cannot_write_release_data(self):
        f = BytesIO()
        ids = dict(control=pair.CONTROL, trial="5" * 64)
        pair.record(f, dict(schema=pair.driver.SCHEMA, script=pair.welcome.DRIVER_SHA, binaries=ids))
        value = pair.take(BytesIO(f.getvalue()))
        self.assertEqual(value["prompt"], pair.REFERENCE)
        self.assertEqual(value["binaries"], ids)
        with self.assertRaises(ValueError):
            pair.welcome.take(BytesIO(f.getvalue()))
        for key in ("wrapper", "prompt", "terminal", "script"):
            with self.assertRaises(ValueError):
                pair.take(BytesIO(f.getvalue().replace(value[key].encode(), b"0" * 64)))

    def test_no_wrong_control_or_self_comparison(self):
        with patch.object(pair.driver, "digest", side_effect=lambda x: x), patch.object(pair, "measure") as launch:
            for binaries in (dict(control="1" * 64, trial="2" * 64),
                             dict.fromkeys(("control", "trial"), pair.CONTROL)):
                with self.assertRaises(ValueError):
                    pair.capture(binaries)
            launch.assert_not_called()

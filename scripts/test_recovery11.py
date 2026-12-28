"""Keep the alpha.10 and alpha.11 recovery frames isolated in one interpreter."""
from pathlib import Path
import unittest

import bench_recovery10 as previous
import bench_recovery11 as current
import bench_welcome10 as editor
from check_release11 import CONTROLLER, EXECUTABLE, VERSION


class RecoveryProtocol(unittest.TestCase):
    def test_earlier_navigation_is_unchanged(self):
        old = previous.protocol(False)
        new = current.protocol(False)
        self.assertEqual(new["build"], dict(sha256=EXECUTABLE, revision=CONTROLLER, version="bh " + VERSION))
        self.assertEqual(new["schema"], "bolt.recovery/11")
        self.assertEqual(new["tools"].pop("bench_recovery11.py"), current.sha(Path(current.__file__)))
        self.assertEqual(dict(new, schema=old["schema"], build=old["build"]), old)
        self.assertEqual((new["cycles"], new["turns"], new["sessions"]), (100, 5000, 10000))
        self.assertEqual(previous.protocol(False), old)
        self.assertIs(previous.ui, editor)
        self.assertNotEqual(previous.ui.VERSION, VERSION)
        self.assertEqual(previous.BUILD["version"], "bh " + editor.VERSION)

    def test_release_frame_distinguishes_the_two_sessions(self):
        key = "abcd" * 8
        tasks = ["bcde" * 8, "cdef" * 8]
        was = previous.frame(key, tasks)
        now = current.driver.frame(key, tasks)
        self.assertNotEqual(now, was)
        self.assertEqual(now, was.replace(editor.VERSION.encode(), VERSION.encode()))

    def test_setup_and_historical_data_cannot_be_scored(self):
        data = current.read_report(Path(__file__).resolve().parents[1] / "evidence/alpha10/interactive/recovery.json")
        with self.assertRaisesRegex(ValueError, "Wrong scope"):
            current.audit(data)
        with self.assertRaisesRegex(ValueError, "Wrong scope"):
            current.audit(dict(data, protocol=current.protocol(True)))
        with self.assertRaisesRegex(ValueError, "Invalid prompt evidence"):
            current.audit(dict(data, protocol=current.protocol(False)))

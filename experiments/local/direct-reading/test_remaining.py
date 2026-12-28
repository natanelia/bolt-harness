"""The observer retains a supervisor failure. No access to hidden source tasks."""
import os
from pathlib import Path
import signal
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import remaining


class Observer(unittest.TestCase):
    def test_pinned_prefix_and_unused_block(self):
        self.assertEqual(len(remaining.initial()), 10)
        self.assertEqual(remaining.plan()["sessions"], 36)

    @unittest.skipUnless(sys.platform == "linux", "Linux pidfd")
    def test_child_status_and_signal(self):
        for code in (0, 2, -signal.SIGTERM):
            pid = os.fork()
            if not pid:
                if code < 0:
                    signal.signal(-code, signal.SIG_DFL)
                    os.kill(os.getpid(), -code)
                os._exit(max(0, code))
            result = remaining.reap(Path("/proc")/str(pid))
            self.assertEqual(result["supervisor_exit"], code)
            self.assertGreaterEqual(result["after_terminal_us"], 0)

    def test_observer_is_restored_even_when_the_session_fails(self):
        original = remaining.run.live.reap
        with self.assertRaises(TypeError):
            remaining.observe()
        self.assertIs(original, remaining.run.live.reap)


if __name__ == "__main__":
    unittest.main()

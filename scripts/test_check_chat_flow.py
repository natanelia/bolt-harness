"""Offline controls for the paused-output terminal trial and its bounded replay."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_chat_flow as flow


def times(raw=100_000):
    return dict(cooked_echo=40_000, raw_edit=raw, stop_to_disconnect=28_000_000,
                resume_to_prompt=2_000_000, before_stop=flow.QUIET_NS, after_disconnect=flow.QUIET_NS,
                paused=2*flow.QUIET_NS + 28_000_000)


class Flow(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "trial.jsonl"
        self.binary = Path(__file__)

    def simulate(self):
        rows = [dict(ns=times(i*100_000), outcome=flow.EXPECTED, task_sha256=f"{i:064x}") for i in range(1, 4)]
        with patch.object(flow, "run", side_effect=rows), \
                patch.object(flow.subprocess, "check_output", return_value=b"bh 5.0.0-test\n"), \
                self.path.open("xb") as stream:
            return flow.capture(self.binary, 3, stream)

    def test_replay_needs_no_binary_or_peer(self):
        expected = self.simulate()
        with patch.object(flow.subprocess, "Popen", side_effect=AssertionError("Unexpected subprocess")):
            self.assertEqual(flow.audit(self.path), expected)
            self.assertEqual(flow.audit(self.path, self.binary), expected)
            with self.assertRaises(ValueError):
                flow.audit(self.path, Path(flow.__file__))
        self.assertNotIn(flow.GOAL, self.path.read_bytes())
        self.assertNotIn(str(self.path.parent).encode(), self.path.read_bytes())
        self.assertEqual(expected["raw_edit"], dict(n=3, p50=200_000, p95=300_000, maximum=300_000))

    def test_offline_faults_even_with_new_checksum(self):
        self.simulate()
        baseline = self.path.read_bytes().splitlines()
        for index, key, value in [
            (0, "drivers", {}), (0, "samples", 4), (0, "setup", {}),
            (1, "outcome", dict(flow.EXPECTED, requests=2)),
            (1, "outcome", dict(flow.EXPECTED, status="answered")),
            (1, "outcome", dict(flow.EXPECTED, unresolved=1)),
            (1, "outcome", dict(flow.EXPECTED, host_changes=True)),
            (2, "task_sha256", json.loads(baseline[1])["task_sha256"]), (2, "sample", 3),
            (2, "ns", dict(times(), after_disconnect=1)), (2, "ns", dict(times(), paused=1)),
            (2, "ns", dict(times(), raw_edit=False)), (2, "prompt", "Unexpected field"),
            (-1, "summary_ns", {}),
        ]:
            with self.subTest(index=index, key=key, value=value):
                rows = list(map(json.loads, baseline))
                rows[index][key] = value
                body = b"".join(map(flow.encode, rows[:-1]))
                rows[-1]["sha256"] = hashlib.sha256(body).hexdigest()
                self.path.write_bytes(body + flow.encode(rows[-1]))
                with self.assertRaises(ValueError):
                    flow.audit(self.path)

    def test_damaged_or_incomplete_log(self):
        self.simulate()
        log = self.path.read_bytes()
        for data in (log[:-1], log + b"\n", b"x"*8192 + log,
                     log.replace(b'"raw_edit":100000,', b'"raw_edit":100001,', 1)):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                flow.audit(self.path)

    def test_each_latency_gate_uses_the_95th_percentile(self):
        rows = [dict(ns=times()) for _ in range(100)]
        for name, limit in flow.P95_NS.items():
            slower = dict(ns=dict(times(), **{name: limit}))
            flow.check_limits(flow.summary(rows[:95] + [slower]*5))
            with self.assertRaisesRegex(ValueError, name):
                flow.check_limits(flow.summary(rows[:94] + [slower]*6))

    def test_scroll_and_privacy_controls(self):
        key = "synthetic-session-key"
        flow.check_output(flow.EMPTY + flow.RESTORED, key)
        for data in (key.encode(), b"PrivateAdvice", b"ExcludedSource", b"\x1b[?1049h",
                     b"\x1b[?1000h", b"\x1b[3J", b"\x1b]52;"):
            with self.assertRaises(ValueError):
                flow.check_output(flow.EMPTY + data, key)


if __name__ == "__main__":
    unittest.main()

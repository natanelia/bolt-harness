"""Positive and negative controls for the two-turn sample audit."""
import hashlib
import unittest

import read_task_peer as fixture
from read_task_audit import validate


def sample(cycle=1):
    source, answer = fixture.fixture(cycle)
    source_hash = hashlib.sha256(source.encode()).hexdigest()
    return dict(cycle=cycle, position=0, arm="bolt", tool="inspect", protocol="local",
                source_sha256=source_hash, result_sha256=source_hash,
                answer_sha256=hashlib.sha256(answer.encode()).hexdigest(), unchanged=True, metadata_fallback=False,
                exit=0, request_bytes=[1380, 2080], requests=2, auxiliary=0, errors=0,
                first_ns=100, first_reply_ns=110, evidence_ns=300,
                second_reply_ns=310, answer_ns=400, wall_ns=500,
                cpu_us=1, maxrss_kib=4096, stdout_bytes=90, stderr_bytes=0)


class ReadTaskAudit(unittest.TestCase):
    def reject(self, **changes):
        with self.subTest(changes=changes), self.assertRaises(ValueError):
            validate(dict(sample(), **changes))

    def test_each_route_and_boundaries(self):
        for position, (arm, tool, protocol) in enumerate([
                ("bolt", "inspect", "local"), ("pi", "read", "messages"),
                ("claude", "Read", "messages"), ("codex", "exec_command", "responses")]):
            row = dict(sample(0), position=position, arm=arm, tool=tool, protocol=protocol)
            validate(row)
            validate(dict(row, stdout_bytes=1, stderr_bytes=131072, request_bytes=[1, 524288]))
        validate(dict(sample(500), answer_ns=25_000_000_000, wall_ns=25_000_000_000, stdout_bytes=131072))
        validate(dict(sample(), answer_ns=310))
        validate(dict(sample(), answer_ns=501))

    def test_strict_shape_and_scalar_types(self):
        row = sample()
        for value in (None, [], "record", dict(row, prompt="unwanted")):
            with self.assertRaises(ValueError):
                validate(value)
        for key, value in row.items():
            with self.subTest(missing=key), self.assertRaises(ValueError):
                validate({k: v for k, v in row.items() if k != key})
            self.reject(**{key: None})
            if type(value) is int:
                self.reject(**{key: float(value)})
                self.reject(**{key: bool(value)})
        self.reject(unchanged=1)
        self.reject(arm=[])
        self.reject(cycle=-1)
        self.reject(cycle=501)
        self.reject(position=-1)
        self.reject(position=4)

    def test_metadata_is_separate_from_protocol_errors(self):
        self.reject(metadata_fallback=True)
        self.reject(metadata_fallback=0)
        codex = dict(arm="codex", tool="exec_command", protocol="responses", metadata_fallback=True)
        validate(dict(sample(), **codex))
        self.reject(**codex, errors=1)

    def test_linked_tool_and_protocol(self):
        self.reject(arm="agy")
        self.reject(tool="read")
        self.reject(protocol="messages")
        self.reject(arm="pi", tool="Read", protocol="messages")
        self.reject(arm="codex", tool="shell_command", protocol="responses")
        self.reject(arm="claude", tool="Read", protocol="responses")

    def test_digest_and_outcome(self):
        for key in ("source_sha256", "result_sha256", "answer_sha256"):
            self.reject(**{key: "0"*64})
        self.reject(source_sha256="a"*64, result_sha256="a"*64)
        self.reject(cycle=2)
        for change in (dict(exit=1), dict(errors=1), dict(auxiliary=1), dict(requests=1),
                       dict(requests=3), dict(unchanged=False)):
            self.reject(**change)

    def test_two_bounded_frames_and_counters(self):
        for bad in ([], [1], [1, 2, 3], [0, 3], [1, 524289], [False, 2], [4, 5.0], (5, 6), "12"):
            self.reject(request_bytes=bad)
        for key, n in (("stdout_bytes", 0), ("stdout_bytes", 131073), ("stderr_bytes", -1),
                       ("stderr_bytes", 131073), ("cpu_us", 0), ("maxrss_kib", 0)):
            self.reject(**{key: n})

    def test_clocks_and_buffered_answers(self):
        for key, n in (("first_ns", 0), ("first_reply_ns", 100), ("evidence_ns", 110),
                       ("second_reply_ns", 299), ("wall_ns", 310), ("answer_ns", 309),
                       ("answer_ns", 25_000_000_001), ("wall_ns", 25_000_000_001)):
            self.reject(**{key: n})


if __name__ == "__main__":
    unittest.main()

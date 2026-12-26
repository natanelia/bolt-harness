"""Offline controls on the original Linux history and resume samples."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import audit_resume as a


class RecoverySamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.expected = a.binary_id(a.LAB, None)
        cls.launcher = a.sha(a.SCRIPTS / "measure_child.cpp")

    def controls(self, key, check, edits, *args):
        original = a.load(a.ARCHIVE / f"history-{key}-a7.json")
        check(original, self.expected, *args)
        with self.assertRaises(ValueError):
            check(original, "0" * 64, *args)
        for n, mutate in enumerate(edits):
            with self.subTest(case=n):
                trial = deepcopy(original)
                mutate(trial)
                with self.assertRaises(ValueError):
                    check(trial, self.expected, *args)

    def test_checkpoint_and_full_replay_are_distinct(self):
        self.controls("session", a.session, [
            lambda r: r["rejected"].pop(),
            lambda r: r["append_command_ns"].pop(),
            lambda r: r["audit"].pop(),
            lambda r: r.update(turns=4900),
            lambda r: r["audit"][0].update(wall_ns=0),
            lambda r: r["samples"][0].update(prompt_ns=True),
            lambda r: r["summary"]["maxrss_kib"].update(p50=1),
            lambda r: r["audit_after"].update(time_ns=1),
            lambda r: r.update(launcher="0" * 64),
        ], self.launcher)

    def test_store_invalidation(self):
        self.controls("tasks", a.history, [
            lambda r: r.update(torn_withheld=False),
            lambda r: r.update(tied_names=1),
            lambda r: r["samples"][1].update(trial=1),
            lambda r: r["samples"][0].update(arm="other"),
            lambda r: r["samples"].pop(),
            lambda r: r["distribution_ns"]["candidate"].update(p95=20),
        ])

    def test_session_discovery(self):
        self.controls("named", a.named, [
            lambda r: r.update(index_bytes=0),
            lambda r: r["warmup"].update(tasks_ns=0),
            lambda r: r["drivers"].update({"bench_history.py": "0" * 64}),
            lambda r: r["samples"][0].update(reopened_ns=r["samples"][0]["named_ns"]),
            lambda r: r["samples"][1].update(trial=1),
            lambda r: r["samples"].pop(),
            lambda r: r["summary"]["named_ns"].update(p50=20),
        ])

    def test_duplicate_keys_and_oversize_are_rejected(self):
        with TemporaryDirectory() as directory:
            p = Path(directory) / "record.json"
            for raw in (b'{"task":{"n":100,"n":1}}', b'{}' + b' ' * 524288):
                p.write_bytes(raw)
                with self.assertRaises(ValueError):
                    a.load(p)


if __name__ == "__main__":
    unittest.main()

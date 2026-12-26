"""Check the seven alpha.8 readers with archived alpha.7 data only. No PTY measurements."""
import hashlib
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_tty8 as tty


class PTYAroundRelease(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        src = tty.archive.LAB
        for name in ("chat.json", "flow.jsonl", "streams.json", "churn.jsonl", "start.jsonl", "preview.jsonl"):
            copyfile(src / "terminal" / name, self.root / name)
        copyfile(src.parent / "development/terminal/flood-100.jsonl", self.root / "flood.jsonl")
        # The old experiment compared two alpha.7 builds. Keep these overrides local
        # to this historical test fixture. No captured result or driver is changed.
        self.release = tty.archive.LINUX_SHA
        control = tty.terminal.header(self.root / "start.jsonl")["binaries"]["control"]
        self.enterContext(patch.object(tty.platforms, "VERSION", tty.archive.VERSION))
        self.enterContext(patch.object(tty.archive, "LINUX_SHA", control))

    def audit(self):
        return tty.audit(self.release, folder=self.root)

    def test_observations_have_different_boundaries(self):
        with patch.object(tty.platforms, "audit",
                          return_value=({}, {"linux-x86_64": {"sha256": self.release}})) as required:
            report = tty.audit(folder=self.root)
        required.assert_called_once_with()
        start = report["welcome"]["sampled_at_prompt"]
        continuous = report["welcome"]["continuous"]
        self.assertEqual(set(start), {"bh", "chat", "tui"})
        self.assertEqual(start["bh"]["trial"]["prompt_pss_kib"], dict(n=100, p50=956, p95=960))
        self.assertEqual(start["bh"]["trial"]["prompt_anon_pss_kib"]["p50"], 60)
        self.assertEqual(start["bh"]["trial"]["prompt_file_pss_kib"]["p50"], 896)
        self.assertEqual(continuous["bh"]["trial"]["elapsed_ns"]["p95"], 5859703)
        self.assertNotIn("elapsed_ns", start["bh"]["control"])
        self.assertNotIn("prompt_pss_kib", continuous["tui"]["trial"])
        self.assertEqual(report["idle_editor_us"]["echo_us"]["p95"], 1342)
        self.assertEqual(report["single_stream"]["cooked_echo_us"]["p95"], 88)
        self.assertEqual(report["single_stream"]["required_gap_status"], "unresolved")
        self.assertEqual(report["burst_churn"]["10"]["pages"], 3000)
        metric = report["independent_floods"]["metrics"]
        self.assertEqual(metric["cooked_echo_ns"]["p95"], 1665295)
        self.assertEqual(metric["editor_echo_ns"]["p95"], 1569116)

    def changed_header(self, name, key, value):
        path = self.root / name
        original = path.read_bytes()
        head, rest = original.split(b"\n", 1)
        row = json.loads(head)
        row[key] = value
        path.write_bytes(tty.flood.encode(row) + rest)
        with self.subTest(file=name, key=key), self.assertRaises(ValueError):
            self.audit()
        path.write_bytes(original)

    def test_target_host_and_plan_binding(self):
        self.changed_header("flow.jsonl", "host", ["Linux", "other", "x86_64", "3.12.14"])
        self.changed_header("flow.jsonl", "version", "bh 5.0.0-alpha.8")
        self.changed_header("churn.jsonl", "cpu", "different")
        self.changed_header("start.jsonl", "binaries", dict(control=self.release, trial=tty.archive.LINUX_SHA))
        self.changed_header("preview.jsonl", "quota", "smaller")
        self.changed_header("flood.jsonl", "profile", "smoke")
        self.changed_header("flood.jsonl", "binary", "a" * 64)

    def test_duplicate_or_incomplete_stream_effects(self):
        path = self.root / "streams.json"
        raw = json.loads(path.read_bytes())
        for key, value in (("command_exit", False), ("first_byte_us", 10**15),
                           ("effect_id", raw["optional"]["metrics"]["effect_id"])):
            data = json.loads(path.read_bytes())
            data["required"]["metrics"][key] = value
            path.write_bytes(tty.flood.encode(data))
            with self.subTest(key=key), self.assertRaises(ValueError):
                tty.streams(path, self.release, [raw["os"], raw["kernel"], raw["machine"]])
            path.write_bytes(tty.flood.encode(raw))

    def test_rehashed_probe_outside_the_flood_is_rejected(self):
        path = self.root / "flood.jsonl"
        rows = [json.loads(line) for line in path.read_bytes().splitlines()]
        rows[-2]["sampled_mib"] = 500
        body = b"".join(tty.flood.encode(row) for row in rows[:-1])
        rows[-1]["sha256"] = hashlib.sha256(body).hexdigest()
        path.write_bytes(body + tty.flood.encode(rows[-1]))
        with self.assertRaisesRegex(ValueError, "probe location"):
            self.audit()

    def test_missing_terminal_record(self):
        path = self.root / "flood.jsonl"
        path.write_bytes(path.read_bytes().rsplit(b"\n", 2)[0] + b"\n")
        with self.assertRaises(ValueError):
            self.audit()


if __name__ == "__main__":
    unittest.main()

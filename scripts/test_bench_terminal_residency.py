"""Replay real PTY evidence without starting a binary or using a model."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

import bench_terminal_residency as bench


RAW = Path(__file__).resolve().parents[1] / "evidence/development/residency/debug.jsonl"


class TerminalResidency(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.out = Path(tmp) / "modified.jsonl"

    def resave(self, rows):
        # Repair only the accidental-corruption check. The semantic assertions
        # must still catch changes inside an apparently complete recording.
        final = dict(rows[-1])
        del final["records_sha256"]
        prefix = b"".join(map(bench.encode, rows[:-1]))
        signature = sha256(prefix + bench.encode(final)).hexdigest()
        self.out.write_bytes(prefix + bench.encode(dict(final, records_sha256=signature)))

    def test_exact_launch_and_read_ranks_exclude_warmups(self):
        self.assertEqual(bench.digest(RAW), "8af72447ade18c3269a99d97873fa0b8139e8e06e6d52feeabbfe19d726dc65e")
        report = bench.audit(RAW)
        self.assertEqual(report["cycles"], 100)
        self.assertEqual(report["profile"], "debug")
        self.assertIs(report["retention_guard"], True)
        self.assertIs(report["check_idle_memory"], True)
        self.assertEqual(report["restored_terminals"], 102)
        rows = list(map(json.loads, RAW.read_bytes().splitlines()))
        for event, key, name in (("launch", "prompt_ns", "prompt_ns"), ("launch", "key_ns", "first_key_ns"),
                                 ("launch", "close_ns", "shutdown_ns"), ("read", "read_ns", "view_ns"),
                                 ("read", "key_ns", "after_view_key_ns")):
            times = sorted(r[key] for r in rows if r.get("event") == event and r["index"] > 0)
            self.assertEqual(report[name], dict(n=100, p50=times[49], p95=times[94]))
        memory = {r["index"]: r["memory"] for r in rows if r.get("event") == "read"}
        self.assertEqual(report["warm"], memory[0])
        self.assertEqual(report["last"], memory[100])
        self.assertEqual(report["max_100_read_growth_kib"], memory[100]["Pss"] - memory[0]["Pss"])

    def test_wrong_or_torn_recordings(self):
        raw = RAW.read_bytes()
        for damaged in (raw[:-1], raw + b"{}\n", raw.replace(b'"cycles":100', b'"cycles":99'),
                        raw.replace(b'"cycles":100', b'"cycles":100,"cycles":100')):
            self.out.write_bytes(damaged)
            with self.assertRaises(ValueError):
                bench.audit(self.out)
        with self.assertRaisesRegex(ValueError, "executable"):
            bench.audit(RAW, Path(__file__))

    def test_reject_false_completion_after_reframing(self):
        for fault in ("gap", "double", "stale", "invented", "clock", "echo", "release", "cleanup", "memory", "fd"):
            rows = list(map(json.loads, RAW.read_bytes().splitlines()))
            changed, last = rows[-2], rows[-3]
            if fault == "gap":
                del rows[2]
            elif fault == "double":
                rows[2] = rows[1]
            elif fault == "stale":
                changed["revision"] = last["revision"]
                changed["excerpt_sha256"] = sha256(bench.expected(last["revision"], True)).hexdigest()
            elif fault == "invented":
                last["excerpt_sha256"] = "f" * 64
            elif fault == "clock":
                rows[-1]["duration_ns"] = 1
            elif fault == "echo":
                rows[2]["key_ns"] = True
            elif fault == "release":
                rows[1]["version"] = "0"
            elif fault == "cleanup":
                rows[-1]["scratch_removed"] = False
            elif fault == "memory":
                last["memory"]["text"] += 300
            elif fault == "fd":
                del last["memory"]["fds"]
            self.resave(rows)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                bench.audit(self.out)

    def test_complete_run_can_fail_growth_or_descriptor_guard(self):
        for field in ("Pss", "fds", "threads"):
            rows = list(map(json.loads, RAW.read_bytes().splitlines()))
            last = rows[-3]["memory"]
            if field == "Pss":
                # Add exactly 2 MiB to the warmed baseline while keeping all
                # rollups and mapping categories physically consistent.
                last.update(next(r["memory"] for r in rows if r.get("event") == "read" and r["index"] == 0))
                for key in ("Rss", "Pss", "initial_pss", "Pss_Anon", "other", "approx_hwm_kib"):
                    last[key] += 2048
            else:
                last[field] += 1
            self.resave(rows)
            with self.subTest(field=field):
                self.assertIs(bench.audit(self.out)["retention_guard"], False)

    def test_color_prompt_and_exact_tail(self):
        identity = "abcdef000001"
        excerpt = bench.expected(identity)
        frame = bench.VIEW.encode() + b"\r\n" + excerpt + bench.PROMPT + bench.READY
        self.assertEqual(bench.validate_excerpt(frame, False), (identity, sha256(excerpt).hexdigest()))
        for broken in (frame[:-1], frame.replace(b"065536", b"065535"),
                       frame.replace(b"0 omitted", b"1 omitted"), frame.replace(b"live, rechecked", b"stale")):
            with self.assertRaises(ValueError):
                bench.validate_excerpt(broken, False)
        with self.assertRaises(ValueError):
            bench.validate_excerpt(frame, True)

    def test_short_run_has_no_retention_verdict(self):
        rows = list(map(json.loads, RAW.read_bytes().splitlines()))
        short = [r for r in rows if r.get("index", 0) <= 2]
        short[0]["cycles"] = 2
        short[-1]["restored"] = 4
        self.resave(short)
        self.assertIsNone(bench.audit(self.out)["retention_guard"])


if __name__ == "__main__":
    unittest.main()

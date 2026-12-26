#!/usr/bin/env python3
"""Synthetic replay and negative controls. Never launch a controller."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_grouped as g


def capture(shape="narrow", pairs=4):
    proof = g.oracle(g.fixture(shape))
    exe = dict(version="bh fixture", sha256="b"*64)
    rows = [dict(schema=g.SCHEMA, seed=g.SEED, binary=exe, pairs=pairs, python="3.11", shape=shape,
                 host=dict(platform=["Linux", "6.18", "x86_64"]), before=dict(time_ns=1), affinity=[2, 3],
                 script=g.drivers(), base=proof["base"], scope=proof["scope"])]
    for i, (pair, arm) in enumerate(g.schedule(pairs)):
        task = f"{i:032x}"
        data = g.expected(arm, task, proof)
        ns = 10**6 * (4 if arm == "scalar" else 3) if pair else 10**9
        rows.append(dict(pair=pair, arm=arm, task=task, **data, settings="a"*64, pss_kib=1024,
                         open_ns=10**6, tools_ns=ns, finish_ns=10**6, exit_ns=10**6,
                         controller_us=2000, client_wait_us=9, process_ns=ns+3*10**6,
                         open_bytes=2048, terminal_bytes=4096,
                         session_bytes=2048+4096+data["wire_bytes"]+len(g.FINISH)))
    rows.append(dict(after=dict(time_ns=2), binary=exe, base=proof["base"]))
    return rows


class Replay(unittest.TestCase):
    def setUp(self):
        def deny(*_, **__):
            raise AssertionError("Replay cannot launch Bolt")
        popen = patch.object(subprocess, "Popen", deny)
        popen.start()
        self.addCleanup(popen.stop)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)/"capture.jsonl"

    def save(self, rows):
        stream = io.BytesIO()
        for r in rows:
            g.record(stream, r)
        self.path.write_bytes(stream.getvalue())

    def test_balanced_blocks(self):
        order = list(g.schedule(100))
        self.assertEqual(len(order), 202)
        self.assertEqual([arm for _, arm in order[2::2]].count("grouped"), 50)
        for n in range(101):
            self.assertEqual(set(order[2*n:2*n+2]), {(n, arm) for arm in g.ARMS})

    def test_oracle_and_replay(self):
        for shape, expected in [("narrow", (1, 521, 1946)), ("wide", (56, 180633, 1954))]:
            files = g.fixture(shape)
            proof = g.oracle(files)
            self.assertEqual(proof["value"]["matches"], [1, 1, 2, 0])
            self.assertEqual(len(set(proof["keys"])), 5)
            self.assertEqual(proof["value"]["line"]["text"], "def invoice_total(total, voucher):\n")
            self.save(capture(shape))
            summary = g.report(self.path, "b"*64)
            a, b = (summary["arms"][arm] for arm in g.ARMS)
            self.assertEqual((summary["files"], summary["source_bytes"], a["wire_bytes"]), expected)
            self.assertEqual(a["calls"], 5)
            self.assertEqual(a["outcome"], b["outcome"])
            self.assertEqual(a["reply_bytes"], b["reply_bytes"])
            self.assertEqual(a["wire_bytes"] - b["wire_bytes"], 72)
            self.assertEqual(b["tools_ns"], dict(n=4, p50=3*10**6, p95=3*10**6))
            self.assertEqual(summary["paired"]["tools_ns"]["grouped_over_scalar"]["p50"], .75)
            self.assertEqual(summary["paired"]["session_bytes"]["scalar_minus_grouped"]["p50"], 72)

    def test_wrong_order_task_or_policy(self):
        for name in ("arm", "task", "pair", "settings"):
            rows = capture()
            rows[4][name] = rows[3][name] if name != "pair" else 2
            if name == "settings":
                rows[4][name] = "0"*64
            self.save(rows)
            with self.subTest(name=name), self.assertRaises(ValueError):
                g.audit(self.path)

    def test_changed_lookup_or_observation(self):
        for key in ("calls", "decisions", "status", "selector", "citation", "artifact", "version"):
            rows = capture()
            row = rows[3]
            if key == "status":
                row["outcome"]["exit"] = False
            elif key == "selector":
                row["lookups"] = row["lookups"][::-1]
            elif key == "citation":
                row["references"][0]["line"] -= 1
            elif key == "artifact":
                row["transcript"] = "0"*64
            elif key == "version":
                rows[0]["script"]["driver"] = "0"*64
            else:
                row[key] -= 1
            self.save(rows)
            with self.subTest(key=key), self.assertRaises(ValueError):
                g.audit(self.path)

    def test_missing_timing_or_output(self):
        for key in ("process_ns", "pss_kib", "request_bytes", "reply_bytes", "terminal_bytes", "open_bytes"):
            rows = capture()
            rows[2][key] = 0
            self.save(rows)
            with self.subTest(key=key), self.assertRaises(ValueError):
                g.audit(self.path)

    def test_rejected_warmup_and_failed_pair(self):
        for i in (1, 4, -2):
            rows = capture()
            rows[i] = dict(pair=rows[i]["pair"], arm=rows[i]["arm"], failure="TimeoutError")
            self.save(rows)
            with self.subTest(index=i), self.assertRaisesRegex(ValueError, "Capture stopped"):
                g.report(self.path)

    def test_pin_and_trailer(self):
        self.save(capture())
        with self.assertRaises(ValueError):
            g.audit(self.path, "0"*64)
        valid = self.path.read_bytes()
        duplicate = valid.replace(b'"base":', b'"base":1,"base":', 1)
        for raw in (valid[:-1], valid+b"\n", valid.splitlines(keepends=True)[0], duplicate):
            self.assertNotEqual(raw, valid)
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                g.audit(self.path)


if __name__ == "__main__":
    unittest.main()

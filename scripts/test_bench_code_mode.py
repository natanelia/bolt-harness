"""Check the dependent read, fixture oracle and failure behavior of the paired audit."""
import io
import itertools
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import bench_code_mode as bench


class CodeMode(unittest.TestCase):
    def test_balanced_order(self):
        order = list(bench.schedule(100))
        self.assertEqual(len(order), 202)
        self.assertEqual([arm for _, arm in order[2::2]].count("code"), 50)
        for pair, ((a, first), (b, second)) in enumerate(zip(order[::2], order[1::2], strict=True)):
            self.assertEqual((a, b), (pair, pair))
            self.assertEqual({first, second}, set(bench.ARMS))

    def test_real_fixture_oracle(self):
        files = bench.fixture()
        proof = bench.oracle(files)
        ref = proof["reference"]
        # Fixed revision and offsets independently observed on the Rust session route.
        self.assertEqual(proof["base"], "cde473435f141890e09b255e33e00b11973922c9900b0637daad9c3157f1aea1")
        self.assertEqual((ref["path"], ref["line"], ref["from"], ref["to"]), ("shop/module5.ts", 282, 8430, 8633))
        self.assertEqual(files[ref["path"]][ref["from"]:ref["to"]], proof["read"]["text"].encode())
        expected = [bench.expected(arm, "a"*32, proof) for arm in bench.ARMS]
        self.assertEqual([(e["decisions"], e["request_bytes"], e["reply_bytes"]) for e in expected],
                         [(3, 123, 1467), (2, 278, 804)])
        for key in ("lookups", "references"):
            self.assertEqual(expected[0][key], expected[1][key])
        files["shop/module0.ts"] += b"// #region apply_discount\n"
        with self.assertRaises(ValueError):
            bench.oracle(files)

    def interact(self, arm, hits):
        prompt = dict(event="decision_required")
        data = [dict(event="plan"), prompt]
        if arm == "ordinary":
            data += [dict(event="observation", result=dict(hits=hits, truncated=False)), prompt]
        result = dict(span="s7")
        data += [dict(event="observation", result=result if arm == "ordinary" else dict(value=result)),
                 prompt, dict(event="terminal")]
        peer = SimpleNamespace(args=["fixture"], stdin=io.BytesIO(), stdout=io.BytesIO(b"".join(map(bench.encode, data))))
        with patch.object(bench, "start_peer", return_value=peer), patch.object(bench, "close"), \
                patch.object(bench, "stop"), patch.object(bench, "clock", side_effect=[100, 250, 271, 314, 335]):
            _, _, _, times, _ = bench.interact([], None, {}, arm)
        self.assertEqual(times, dict(open_ns=150, tools_ns=21, finish_ns=43, exit_ns=21, process_ns=235))
        return list(map(json.loads, peer.stdin.getvalue().splitlines()))

    def test_live_dependency_and_clock_boundaries(self):
        hits = [dict(path="different.py", line=n) for n in (80, 94)]
        finish = dict(op="finish", answer=bench.ANSWER, refs=["s7"])
        self.assertEqual(self.interact("ordinary", hits), [
            bench.SEARCH, dict(op="inspect", path="different.py", start=80, end=94), finish])
        self.assertEqual(self.interact("code", []), [bench.PROGRAM, finish])
        for bad in [hits[:1], hits + hits, [hits[0], dict(hits[1], path="other.py")]]:
            with self.assertRaisesRegex(ValueError, "markers"):
                self.interact("ordinary", bad)

    def test_offline_audit(self):
        counter = itertools.count()

        def simulate(binary, project, home, arm, proof):
            task = f"{next(counter):032x}"
            return dict(arm=arm, task=task, settings="a"*64, open_ns=1000, tools_ns=1200,
                        finish_ns=700, exit_ns=100, process_ns=3000, client_wait_us=1,
                        controller_us=1, pss_kib=1200, **bench.expected(arm, task, proof))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "data.jsonl"
            binary = Path(__file__)
            meta = dict(sha256=bench.sha(binary), version="bh 5.0.0-test")
            with patch.object(bench, "trial", side_effect=simulate), patch.object(bench, "describe", return_value=meta), \
                    patch.object(bench, "host_info", return_value=dict(platform=["Linux", "test", "x86_64"])), \
                    patch.object(bench, "environment", return_value=dict(time_ns=1)):
                bench.measure(binary, 2, root, output)
            self.assertNotIn(bench.QUERY, output.read_text())
            self.assertNotIn(directory, output.read_text())
            for arm, rows in bench.audit(output).items():
                self.assertEqual([(r["arm"], r["pair"]) for r in rows], [(arm, 1), (arm, 2)])

            data = list(map(json.loads, output.read_bytes().splitlines()))

            def reject(records):
                output.write_bytes(b"".join(map(bench.encode, records)))
                with self.assertRaises(ValueError):
                    bench.audit(output)

            reject(data[:-1])
            reject(data + data[-1:])
            reject(data[:3] + [data[4], data[3]] + data[5:])
            for change in [dict(pair=0), dict(task=data[1]["task"]), dict(settings="b"*64),
                           dict(lookups=[]), dict(references=[]), dict(transcript="0"*64),
                           dict(wire_bytes=0), dict(decisions=4), dict(tools_ns=1221),
                           dict(client_wait_us=9), dict(private="unexpected")]:
                with self.subTest(change=change):
                    reject(data[:3] + [dict(data[3], **change)] + data[4:])


if __name__ == "__main__":
    unittest.main()

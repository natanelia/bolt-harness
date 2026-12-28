"""Offline tests for recovery measurement and replay. All timings and IDs are invented."""
from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_recovery10 as b


def fixture(smoke=True):
    config = b.protocol(smoke)
    ids = iter(f"{i:032x}" for i in range(2 * config["sessions"] + config["turns"] + 1))
    ordered = [[next(ids), next(ids)] for _ in range(config["sessions"])]
    key = next(ids)
    tasks = [next(ids) for _ in range(config["turns"])]
    store = dict(ids=b.digest([ordered, key, tasks]),
                 page=dict(files=2*len(ordered), bytes=90000 if smoke else 2_000_000, sha256="a"*64, project_empty=True,
                           source_sha256=b.proof(b.named.SOURCE)["sha256"]),
                 history=dict(files=len(tasks)+1, bytes=80000 if smoke else 1_000_000, sha256="b"*64,
                              checkpoint=dict(bytes=72+48*len(tasks), sha256="c"*64)))
    host = dict(cpus=[4], kernel="test", machine="x86_64", quota="test", model="test", python="test")
    env = dict(cpu="test", memory_events="test", memory_limit="test", load=[0, 1, 2], pressure={}, io="")
    outputs = b.outputs(ordered, key, tasks)
    rows = []
    for n, order in b.schedule(config["cycles"]):
        arms = {a: dict(wall_ns=(n or 100)*1000, cpu_us=2, user_us=1, system_us=1,
                        output=b.proof(outputs[a])) for a in order}
        arms["prompt"]["edit"] = b.proof(b.ECHO + b.CLEAR)
        rows.append(dict(trial=n, order=order, arms=arms))
    return dict(protocol=config, host=host, before=dict(env, time_ns=10), after=dict(env, time_ns=90000),
                workers=1, setup_ns=10000 if smoke else 1_000_000,
                ordered=ordered, session=key, tasks=tasks, append_ns=[50]*len(tasks),
                initial=store, final=copy.deepcopy(store), warmup=rows[0], measured_ns=50000 if smoke else 50_000_000,
                samples=rows[1:], controls=b.controls(ordered, key, tasks), summary=b.summary(rows[1:]))


class Recovery10(unittest.TestCase):
    def test_full_plan_and_nearest_rank(self):
        config = b.protocol(False)
        self.assertEqual([config[k] for k in ("page", "sessions", "turns", "cycles")],
                         [10, 10000, 5000, 100])
        warmup, *rows = b.schedule(100)
        self.assertEqual(warmup[0], 0)
        self.assertEqual([n for n, _ in rows], list(range(1, 101)))
        for i in range(4):
            for arm in b.ARMS:
                self.assertEqual(sum(order[i] == arm for _, order in rows), 25)
        self.assertEqual(b.distribution(range(1, 101)), dict(n=100, p50=50, p95=95))

    def test_distinct_obligations(self):
        r = fixture()
        result = b.audit(r, True)
        self.assertIsNone(result["p95_below_target"])
        self.assertEqual(result["summary"]["prompt"]["wall_ns"], dict(n=4, p50=2000, p95=4000))
        with self.assertRaisesRegex(ValueError, "scope"):
            b.audit(r)
        wire = b.outputs(r["ordered"], r["session"], r["tasks"])
        self.assertTrue(wire["prompt"].endswith(b.ui.READY))
        self.assertIn(b"No grants or conversation restored.", wire["prompt"])
        self.assertIn(b"No files selected.", wire["prompt"])
        page = json.loads(wire["page"])["result"]
        self.assertEqual([x["latest"] for x in page["sessions"]], [x[0] for x in r["ordered"][:-11:-1]])
        for name, count in (("query", 1), ("audit", 13)):
            row = json.loads(wire[name])["result"]
            self.assertEqual(row["journals_checked"], count)
            self.assertEqual([e["turn"] for e in row["entries"]], list(range(2, 14)))
            self.assertFalse(row["current"] or row["grants_restored"] or
                             row["context_restored"] or row["effects_replayed"])

    def test_replay_rejects_semantic_damage_even_with_a_fresh_envelope(self):
        for route, value in [
            ("protocol.build.sha256", "d"*64), ("protocol.tools.bench_recovery10.py", "d"*64),
            ("protocol.smoke", 1), ("host.cpus", []), ("after.time_ns", 10),
            ("samples.0.order", list("abcd")), ("samples.0.arms.prompt.wall_ns", True),
            ("samples.0.arms.query.cpu_us", 5), ("samples.0.arms.page.system_us", -1),
            ("samples.1.arms.prompt.output", b.proof(b.check_chat.PROMPT)),
            ("samples.2.arms.prompt.edit", b.proof(b.ECHO)),
            ("warmup.arms.query.output.sha256", "0"*64),
            ("warmup.trial", False), ("samples.0.arms.audit.extra", 0),
            ("samples.0.arms.page.output.bytes", 1.0), ("samples.3.trial", 3),
            ("summary.audit.wall_ns.p95", 5000), ("measured_ns", 1), ("setup_ns", 5),
            ("ordered.0.1", "0"*32), ("tasks.0", "z"*32), ("append_ns.0", 0),
            ("final.page.bytes", 1), ("controls.foreign_page.exit", 2),
            ("controls.task_torn_chat.exit", 0), ("controls.earliest_task_torn_latest.exit", 6),
            ("controls.earliest_task_torn_audit.exit", 0), ("controls.task_substituted.output.bytes", 0)
        ]:
            with self.subTest(field=route):
                report = fixture()
                cursor = report
                keys = route.split(".", 2) if route.startswith("protocol.tools.") else route.split(".")
                for part in keys[:-1]:
                    cursor = cursor[int(part) if isinstance(cursor, list) else part]
                cursor[int(keys[-1]) if isinstance(cursor, list) else keys[-1]] = value
                with self.assertRaises(ValueError):
                    b.audit(report, True)

    def test_output_swaps_and_missing_controls(self):
        r = fixture()
        arms = r["samples"][0]["arms"]
        arms["audit"]["output"] = arms["query"]["output"]
        with self.assertRaisesRegex(ValueError, "audit evidence"):
            b.audit(r, True)
        r = fixture()
        r["samples"].pop()
        with self.assertRaisesRegex(ValueError, "trial count"):
            b.audit(r, True)
        r = fixture()
        for name in list(r["controls"]):
            removed = r["controls"].pop(name)
            with self.subTest(case=name), self.assertRaisesRegex(ValueError, "control"):
                b.audit(r, True)
            r["controls"][name] = removed

    def test_checkpoint_order_and_digest(self):
        r = fixture()
        key, tasks = r["session"], r["tasks"]
        magic, count, ctx = b"BHS1", len(tasks).to_bytes(4, "little"), b"c"*32
        entries = b"".join(bytes.fromhex(t)+b"x"*32 for t in tasks)
        sha = hashlib.sha256(b"bolt.session-list/1"+magic+key.encode()+ctx+entries+count)
        raw = magic+count+ctx+sha.digest()+entries
        self.assertEqual(b.check_index(raw, key, tasks), b.proof(raw))
        for bad in [raw[:-1], raw[:-48], raw+b"?", raw[:72]+b"1"+raw[73:]]:
            with self.assertRaises(ValueError):
                b.check_index(bad, key, tasks)
        with self.assertRaises(ValueError):
            b.check_index(raw, key, tasks[::-1])
        with self.assertRaises(ValueError):
            b.check_index(raw, "e"*32, tasks)

    def test_fault_injection_restores_bytes_and_mtime_on_failure(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            path = Path(temp)/"journal"
            path.write_bytes(b"complete")
            os.utime(path, ns=(b.nav.STAMP,)*2)
            with self.assertRaisesRegex(RuntimeError, "stop"):
                with b.changed(path, lambda raw: raw[:-1]):
                    self.assertEqual(path.read_bytes(), b"complet")
                    raise RuntimeError("stop")
            self.assertEqual(path.read_bytes(), b"complete")
            self.assertEqual(path.stat().st_mtime_ns, b.nav.STAMP)

    def test_cli_replay_does_not_launch_programs(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            path = Path(temp)/"report.json"
            r = fixture()
            wire = b.encode(dict(r, sha256=b.digest(r)))
            path.write_bytes(wire)
            sink = io.StringIO()
            with patch.object(sys, "argv", ["bench", "--audit", str(path), "--smoke"]), \
                    patch.object(b.subprocess, "Popen", side_effect=AssertionError("Unexpected launch")), \
                    redirect_stdout(sink):
                b.main()
            self.assertEqual(json.loads(sink.getvalue()), b.audit(r, True))
            for bad in (wire[:-1], wire.replace(b'"workers":1', b'"workers":2'),
                        wire.replace(b'"workers":1', b'"workers":1,"workers":1'), b" "*(2*1024*1024+1)):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    b.nav.read_report(path)

    @patch.object(b.platform, "system", lambda: "Linux")
    @patch.object(b.platform, "machine", lambda: "x86_64")
    def test_capture_rejects_managed_or_unpinned_launch(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            root = Path(temp)
            source = root/"example"
            source.write_bytes(b"not a controller")
            with patch.dict(os.environ, BOLT_MANAGED_POLICY="managed"), self.assertRaisesRegex(ValueError, "unmanaged"):
                b.capture(source, root, 1, True)
            with patch.dict(os.environ, clear=True), patch.object(b.subprocess, "Popen") as launch, \
                    self.assertRaisesRegex(ValueError, "d893691"):
                b.capture(source, root, 1, True)
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()

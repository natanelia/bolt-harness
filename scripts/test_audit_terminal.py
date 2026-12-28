"""Unit controls for the release-specific checks around the raw benchmark readers."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_terminal as lab


class TerminalAudit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "terminal"
        self.folder.mkdir()
        self.exe = Path(__file__)
        self.binary, self.control = lab.sha(self.exe), "c" * 64
        self.platform = ["Linux", "test", "x86_64"]
        self.cpu = "test cpu"
        self.pair = dict(trial=self.binary, control=self.control)

    def save(self, name, data):
        path = self.folder / name
        path.write_text(json.dumps(data) + "\n")
        return path

    def reject(self, path, check, *changes):
        original = json.loads(path.read_bytes())
        for *keys, wrong in changes:
            with self.subTest(file=path.name, fields=keys):
                row = deepcopy(original)
                obj = row
                for k in keys[:-1]:
                    obj = obj[k]
                obj[keys[-1]] = wrong
                self.save(path.name, row)
                with self.assertRaises(ValueError):
                    check()
        self.save(path.name, original)

    def test_incomplete_or_ambiguous_header(self):
        path = self.folder / "bad.jsonl"
        for body in (b'{"count":1}', b'{"count":true}\n', b'{"count":0,"count":1}\n'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                path.write_bytes(body)
                lab.header(path, count=1)

    def test_idle_latency_and_provenance(self):
        chat = lab.check_chat
        path = self.save("chat.json", dict(chat.identity(self.exe), script=lab.historical_recorder(chat), condition=chat.IDLE,
                                           samples=[dict(ready_us=400, echo_us=x) for x in range(1, 101)]))
        check = lambda: lab.idle(path, self.binary)
        self.assertEqual(check()["echo_us"], dict(p50=50, p95=95, n=100))
        self.reject(path, check, ("binary", self.control), ("script", self.control), ("samples", []),
                    ("samples", 0, "ready_us", False), ("samples", 2, "echo_us", -1))

    def test_stream_flood_and_lost_required_data(self):
        # Hand-specified 500 MiB stream boundaries and only the relevant receipt fields.
        diagnostics = dict(withheld=True, category=None, invalid_utf8_at=None, focus=[262139904, 262156288],
                           lost=[[4096, 262139904], [262156288, 524255232]], head_end=4096, tail_start=524255232)
        metrics = dict(bytes_out=381, bytes_err=524288000, truncated=True, diagnostics=diagnostics)
        a = dict(status="answered", elapsed_us=400, command_us=500, metrics=metrics,
                 memory=dict(controller_pss_peak_sample_kib=1000))
        b = dict(a, status="unresolved", metrics=dict(metrics, bytes_out=524288381, stdout_lost=[98387, 524288381]))
        a["echo"] = [dict(at_mib=1+i*498//100, echo_us=i+1, pss_kib=200+i) for i in range(100)]
        identity = lab.check_streams.identity(self.exe)
        identity["drivers"] = lab.archived_map(identity["drivers"])
        path = self.save("streams.json", dict(schema="bolt.streams/1", **identity,
                                              os="Linux", kernel="test", machine="x86_64", mib=500,
                                              optional=a, required=b))
        check = lambda: lab.streams(path, self.binary, self.platform)
        self.assertEqual(check(), dict(echo_us=dict(p50=50, p95=95, n=100), echo_peak_pss_kib=299,
                                       required="unresolved"))
        self.reject(path, check, ("binary", self.control), ("drivers", "codex_cli.py", self.control),
                    ("mib", 499), ("optional", "echo", 99, "at_mib", 500), ("optional", "echo", 7, "at_mib", 1),
                    ("optional", "echo", 1, "pss_kib", 0), ("required", "status", "answered"),
                    ("required", "memory", "controller_pss_peak_sample_kib", None),
                    ("optional", "metrics", "bytes_out", 380),
                    ("required", "metrics", "stdout_lost", [262144, 524288381]),
                    ("optional", "metrics", "diagnostics", "lost", []),
                    ("required", "metrics", "diagnostics", "withheld", False))

    def test_retention_profiles(self):
        path = self.save("churn.jsonl", dict(binary=self.binary, script=lab.sha(Path(lab.bench_churn.__file__)),
                                             machine="x86_64", kernel="test", cpu=self.cpu,
                                             interval_ms=0, cycles=100, pages=3, size_mib=4))
        rows = [dict(sessions=n, pss_growth_kib=[64]*n, fds_growth=[0]*n, threads_growth=[0]*n,
                     total_pages=n*300, prompt_pss_peak_kib=1100*n) for n in (1, 10)]
        with patch.object(lab.check_churn, "audit", return_value=dict(complete=True, samples=rows)):
            check = lambda: lab.churn(path, self.binary, "test", self.cpu)
            self.assertEqual(check()["10"]["pages"], 3000)
            self.reject(path, check, ("cycles", 99), ("pages", 1), ("interval_ms", 300000), ("size_mib", 1))
            rows[1]["pss_growth_kib"][2] = 2048
            with self.assertRaises(ValueError):
                check()
            rows[1]["pss_growth_kib"][2] = 1
            rows[1]["sessions"] = 9
            with self.assertRaises(ValueError):
                check()

    def test_paired_builds_and_command_controls(self):
        welcome, layout = lab.bench_welcome, lab.bench_layout
        common = dict(platform=self.platform, binaries=self.pair, cycles=100, copies=8)
        start = dict(**common, script=lab.historical_recorder(welcome), cpu=self.cpu)
        self.save("start.jsonl", dict(start, schema=welcome.SCHEMA))
        preview = self.save("preview.jsonl", dict(start, schema=welcome.CONTINUOUS))
        self.save("layout.jsonl", dict(**common, schema=layout.SCHEMA, script=lab.sha(Path(layout.__file__))))
        for core in (2, 3):
            command = self.save(f"commands-{core}.jsonl",
                                dict(binaries=self.pair, cycles=240, copies=8, affinity=[core], kernel="test",
                                     cpu=self.cpu, launcher=lab.sha(lab.bench_commands.SOURCE),
                                     measure=lab.sha(Path(lab.bench_commands.__file__))))
        memory = dict(trial=[dict(checker=lab.CHECKER)], control=[dict(checker=lab.CONTROL_CHECKER)])
        sample = (dict(help={"chat": "digest"}), dict(ask="fixture", version="bh " + lab.VERSION), {})
        with patch.object(welcome, "audit", return_value={"arm": [dict(release=lab.VERSION)]}), \
                patch.object(layout, "audit", return_value=memory), \
                patch.object(lab.audit_commands, "audit", return_value=sample) as commands:
            check = lambda: lab.paired(self.folder, self.pair)
            self.assertEqual(check(), (self.platform, self.cpu))
            self.reject(preview, check, ("schema", welcome.SCHEMA), ("binaries", "trial", self.control),
                        ("script", self.binary), ("cycles", 99))
            self.reject(command, check, ("affinity", [2]), ("cycles", 100), ("copies", 1), ("cpu", "other"))
            commands.side_effect = [sample, (dict(help={}), *sample[1:])]
            with self.assertRaisesRegex(ValueError, "help"):
                check()
            memory["trial"][0]["checker"] = lab.CONTROL_CHECKER
            with self.assertRaisesRegex(ValueError, "checker"):
                check()

    def test_flow_shape_and_matching_release(self):
        flow = self.save("flow.jsonl", dict(binary=self.binary, version="bh " + lab.VERSION, samples=100,
                                            host=[*self.platform, "3.11"]))
        totals = {k: dict(p95=20) for k in lab.check_chat_flow.P95_NS}
        with patch.object(lab, "prompt_pairs", return_value=(self.platform, self.cpu)) as confirm, \
                patch.object(lab, "paired", return_value=(self.platform, self.cpu)), \
                patch.object(lab.check_chat_flow, "audit", return_value=totals), \
                patch.object(lab, "streams"), patch.object(lab, "idle"), patch.object(lab, "churn"):
            check = lambda: lab.audit(self.root, self.binary, self.control)
            self.assertEqual(check()["flow_p95_ns"]["raw_edit"], 20)
            confirm.assert_called_once_with(self.folder / "confirmation", self.pair, 500)
            confirm.return_value = (self.platform, "other CPU")
            with self.assertRaisesRegex(ValueError, "500-pair"):
                check()
            confirm.return_value = (self.platform, self.cpu)
            self.reject(flow, check, ("binary", self.control), ("samples", 10), ("host", 0, "Darwin"))
            totals["raw_edit"]["p95"] = lab.check_chat_flow.P95_NS["raw_edit"]
            with self.assertRaisesRegex(ValueError, "raw_edit"):
                check()


if __name__ == "__main__":
    unittest.main()

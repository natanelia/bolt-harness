"""Replay the five archived alpha.8 PTY captures and its real 5,000-turn run.

For test coverage only, duplicate the archived *native* command rows to form
identical, synthetic arm pairs. Never interpret these as release comparisons.
"""
import json
from copy import deepcopy
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import audit_tty9 as report

paired = report.paired


def paired_fixture(archive):
    r = paired.window.read_report(archive / "window.json")
    original = [r["warmup"], *r["samples"]]
    trials = []
    for i, order in paired.schedule(100):
        row = original[i]["arms"]["native"].copy()
        del row["tasks_ns"], row["stale_reviews"]
        row["result_sha256"] = paired.digest(paired.window.sessions(r["expected"]))
        trials.append(dict(trial=i, order=order, arms={arm: row.copy() for arm in order}))
    return dict(r, schema=paired.SCHEMA, drivers=paired.drivers(), controls=dict.fromkeys(paired.TOOLS, r["controls"]),
                warmup=trials[0], samples=trials[1:], summary=paired.summary(trials[1:]))


class Terminal(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(mock.patch("subprocess.Popen", side_effect=AssertionError("No child processes")))
        for name in report.FILES:
            if name != "window.json":
                copyfile(report.tty.LAB / name, self.folder / name)
        self.record = paired_fixture(report.tty.LAB)
        tools = {k: self.record["tools"][k].copy() for k in paired.TOOLS}
        self.enterContext(mock.patch.object(paired, "TOOLS", tools))
        self.pins = {key: dict(version=tool["version"].removeprefix("bh "), sha256=tool["sha256"])
                     for key, tool in zip(("control", "trial"),
                                          (paired.TOOLS["control"], paired.TOOLS["candidate"]), strict=True)}

    def replay(self):
        packet = dict(self.record, sha256=paired.digest(self.record))
        (self.folder / "window.json").write_bytes(paired.encode(packet))
        return report.replay(self.folder, self.pins)

    def test_paired_navigation_and_independent_recovery(self):
        result = self.replay()
        self.assertEqual(set(result["captures"]), set(report.FILES))
        self.assertNotIn("welcome", result["terminal"])
        self.assertEqual(result["terminal"]["burst_churn"]["10"]["pages"], 3000)
        session = report.history.resume.load(report.tty.LAB / "session.json")
        self.assertEqual(result["sessions"]["session"]["prompt_ns"], session["summary"]["prompt_ns"])
        self.assertEqual(result["sessions"]["session"]["replay_ns"], session["audit_summary"]["wall_ns"])
        self.assertEqual(result["sessions"]["window"]["paired"]["wall_ns"]["tied"], 100)
        self.assertEqual(sum(order[0] == "candidate" for _, order in list(paired.schedule(100))[1:]), 50)

    def test_changed_tools_or_environment(self):
        for change in (lambda: self.pins["trial"].update(version="other"),
                       lambda: self.record["tools"]["control"].update(sha256="a" * 64),
                       lambda: self.record["host"].update(python="other"),
                       lambda: self.record["host"].update(model="other"),
                       lambda: self.record["host"].update(cpus=[0])):
            initial = deepcopy((self.pins, self.record))
            change()
            with self.subTest(case=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                self.replay()
            self.pins, self.record = initial

    def test_no_substituted_pages_or_weakened_plan(self):
        for change in (lambda r: r.update(sessions=12), lambda r: r.update(workers=True),
                       lambda r: r.update(cycles=99), lambda r: r["samples"].pop(),
                       lambda r: r["warmup"]["order"].reverse(),
                       lambda r: r["samples"][0]["arms"]["candidate"].update(launches=True),
                       lambda r: r["samples"][0]["arms"]["control"].update(result_sha256="c" * 64),
                       lambda r: r["samples"][42]["arms"]["control"].update(cpu_us=0),
                       lambda r: r["controls"]["candidate"]["other_root"].update(effects_replayed=1),
                       lambda r: r["controls"]["control"].update(no_history="answered"),
                       lambda r: r["summary"]["paired"]["wall_ns"].update(tied=99),
                       lambda r: r["final"].update(bytes=1),
                       lambda r: r["drivers"].pop("bench_session_window9.py")):
            modified = deepcopy(self.record)
            change(modified)
            with self.subTest(case=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                paired.audit(modified, 10000, 100)

    def test_legacy_comparison_does_not_satisfy_native_pair(self):
        old = paired.window.read_report(report.tty.LAB / "window.json")
        with self.assertRaises(ValueError):
            paired.audit(old, 10000, 100)

    def test_torn_history_and_duplicate_churn_counter(self):
        path = self.folder / "session.json"
        data = path.read_bytes()
        path.write_bytes(data[:-100])
        with self.assertRaises(ValueError):
            self.replay()
        path.write_bytes(data)
        path = self.folder / "churn.jsonl"
        path.write_bytes(path.read_bytes().replace(b'"sessions":1,', b'"sessions":9,"sessions":1,', 1))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.replay()

    def test_files_must_remain_stable(self):
        original = report.history.checkpoint

        def changed(*args):
            result = original(*args)
            with (self.folder / "session.json").open("ab") as stream:
                stream.write(b" ")
            return result

        with mock.patch.object(report.history, "checkpoint", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "Changed terminal evidence"):
                self.replay()

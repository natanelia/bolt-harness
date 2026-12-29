"""Simulation only. No CLI launches, account access or real timings."""
from collections import defaultdict
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import revision3_cli as lab
import test_bench_cli as commands
import test_bench_edit_task as edits
import test_bench_first_screen as screens
import test_bench_read_task as reads


BINARY = Path(__file__)
CANDIDATE = lab.cli.pinned(BINARY)
HOST = dict(os="Linux", machine="x86_64", cpu="simulated", kernel="simulation", quota=None,
            affinity=[0], python="test")
START = dict(time_ns=1, load=[0, 0, 0], io=None, cpu=None, pressure={}, memory_limit=None, memory_events=None)


def synthetic(name, n, missing=False):
    """Build complete synthetic rows with the original drivers' public test fixtures."""
    h = lab.expected(name, CANDIDATE, n)
    h.update(host=HOST, start=START)
    rows = []
    if name == "commands":
        groups = lab.cli.buckets()
        with patch.dict(commands.VERSIONS, bolt=lab.VERSION):
            for i, sequence in lab.cli.order(n):
                for j, (arm, flag) in enumerate(sequence):
                    sample, _ = lab.cli.measured(*commands.result(arm, flag), arm, flag)
                    rows.append(dict(cycle=i, position=j, arm=arm, flag=flag, **sample))
                    if i:
                        groups[flag][arm].append(sample)
        summary = lab.cli.summary(groups)
    elif name in ("terminal", "pss"):
        pss = name == "pss"
        with lab.controls():
            rows = screens.fixture(pss, n)[1:-1]
        groups = lab.tty.groups()
        for row in rows:
            if row["cycle"]:
                if pss and missing and row["arm"] == "pi" and row["cycle"] == 1:
                    row["pss"] = screens.memory("changed")
                groups[row["arm"]].append(row)
        summary = (lab.tty.pss_summary if pss else lab.tty.summary)(groups)
    else:
        groups = defaultdict(list)
        for i, sequence in lab.read.order(n):
            for j, arm in enumerate(sequence):
                if name == "read-task":
                    row = dict(reads.sample(i), arm=arm, tool=h["tools"][arm],
                               protocol=h["protocols"][arm], position=j)
                else:
                    row = edits.sample(arm, j, i)
                rows.append(row)
                if i:
                    groups[arm].append(row)
        summary = lab.DRIVERS[name].summary(groups)
    return [h, *rows, dict(summary=summary, end=dict(time_ns=2))]


class Lab(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"attempt"
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch")))

    def capture(self, rounds=1, missing=False, fail=None):
        def simulate(name, paths, node, n, target):
            if name == fail:
                target.write_bytes(b"partial")
                raise ValueError("never store this diagnostic")
            target.write_bytes(reads.serialize(synthetic(name, n, missing)))
            if name == "pss" and missing:
                raise SystemExit(5)

        with patch.object(lab, "locations", return_value=({}, None)), \
                patch.object(lab, "verify_stage", return_value=lab.registration(CANDIDATE, rounds)), \
                patch.object(lab, "conduct", side_effect=simulate), redirect_stderr(io.StringIO()):
            lab.capture(BINARY, None, None, self.root, rounds)

    def test_scoped_editor_gate_and_argv(self):
        original = lab.tty.MARKERS
        argv = sys.argv

        def collect():
            self.assertIn("--pss", sys.argv)
            self.assertEqual(sys.argv[sys.argv.index("--cycles")+1], "1")
            self.assertEqual(lab.tty.MARKERS["pi"], original["pi"])
            grid = lab.tty.Screen()
            grid.feed("Bolt New chat What should we build?".encode())
            self.assertEqual(lab.tty.visible("bolt", grid), (True, False))
            grid.feed(" Ask Bolt to build, fix, or explain… / Commands Ctrl+J New line Enter ↵".encode())
            self.assertEqual(lab.tty.visible("bolt", grid), (True, True))
            raise ValueError("stop")

        with patch.object(lab.tty, "main", collect), self.assertRaises(ValueError):
            lab.conduct("pss", dict.fromkeys(lab.cli.ARMS, BINARY), BINARY, 1, self.root)
        self.assertIs(lab.tty.MARKERS, original)
        self.assertIs(sys.argv, argv)

    def test_smoke_is_never_a_release(self):
        self.capture()
        result = lab.audit(self.root, 1, BINARY)
        self.assertEqual(result["closest"], {})
        self.assertEqual(result["study"], "smoke")
        self.assertIn("Setup check only", lab.render(result))
        self.assertNotEqual(result["binaries"]["pi"]["modules"], result["historical_pi"])
        with self.assertRaises(ValueError):
            lab.audit(self.root, 100)
        with self.assertRaises(ValueError):
            lab.audit(self.root, 1, lab.HERE)
        with self.assertRaises(FileExistsError):
            self.capture()

    def test_simulated_full_replay_excludes_noneditor_arms(self):
        self.capture(100)
        result = lab.audit(self.root, 100)
        self.assertEqual(result["closest"]["screen_ns"], ["pi"])
        self.assertEqual(result["closest"]["pss_kib"], ["pi"])
        self.assertEqual(set(result["closest"]["read_evidence_ns"]), {"pi", "codex", "claude"})
        self.assertEqual(result["metrics"]["screen_ns"]["claude"], None)
        self.assertEqual(result["quality"]["agy"]["read"], None)
        self.assertEqual(result["metadata_fallback"]["edit"]["codex"], 100)
        paired = result["paired"]["read"]["pi"]["paired_delivered_ns"]
        self.assertEqual(paired["bolt_earlier"], 0)
        self.assertIn("Fastest eligible peer", lab.render(result))

    def test_pss_gap_withholds_affected_distribution(self):
        self.capture(missing=True)
        data = lab.audit(self.root, 1)
        self.assertEqual(data["status"], "partial")
        self.assertEqual(data["quality"]["pi"]["pss"]["changed"], 1)
        self.assertIsNone(data["metrics"]["pss_kib"]["pi"])
        self.assertEqual(data["quality"]["pi"]["edit"], 1)

    def test_interrupted_run_preserves_partial_without_success(self):
        with self.assertRaises(ValueError):
            self.capture(fail="read-task")
        failure = lab.read_record(self.root/"failure.json")
        self.assertEqual(failure["stage"], "read-task")
        self.assertEqual(set(failure["completed"]), {"commands", "terminal", "pss"})
        self.assertNotIn("never store this diagnostic", str(failure))
        self.assertEqual((self.root/"read-task.jsonl").read_bytes(), b"partial")
        self.assertFalse((self.root/"receipt.json").exists())
        with self.assertRaises(ValueError):
            lab.audit(self.root, 1)

    def test_recomputed_hash_does_not_validate_wrong_source_or_timing(self):
        changes = (
            ("commands", lambda rows: rows[1].update(exit=1)),
            ("commands", lambda rows: rows[0]["binaries"]["pi"]["modules"].update(entries=99)),
            ("terminal", lambda rows: rows[0]["drivers"].update(launcher="0"*64)),
            ("terminal", lambda rows: rows[0]["markers"]["bolt"].update(gate=["Bolt"])),
            ("pss", lambda rows: rows[0]["binaries"]["codex"]["package"].clear()),
            ("read-task", lambda rows: rows[0]["drivers"].update(local="0"*64)),
            ("read-task", lambda rows: rows[1].update(unchanged=False)),
            ("edit-task", lambda rows: rows[1]["artifact"].update(checkout="")),
            ("edit-task", lambda rows: rows[-1]["summary"]["bolt"]["wall_ns"].update(p95=0)),
        )
        plan = lab.registration(CANDIDATE, 1)
        for name, change in changes:
            with self.subTest(name=name, line=change.__code__.co_firstlineno):
                rows = json.loads(json.dumps(synthetic(name, 1)))
                change(rows)
                self.root.write_bytes(reads.serialize(rows))
                with self.assertRaises(ValueError):
                    lab.assess(name, self.root, plan)

    def test_cross_run_mix_and_missing_receipt(self):
        self.capture()
        path = self.root/"receipt.json"
        trailer = lab.read_record(path)
        trailer["result"] = "0"*64
        path.write_bytes(lab.cli.encode(trailer))
        with self.assertRaises(ValueError):
            lab.audit(self.root, 1)
        path.unlink()
        with self.assertRaises(ValueError):
            lab.audit(self.root, 1)

    def test_rejects_old_pi_tree_before_launch(self):
        stage = self.root
        paths = {arm: stage/arm for arm in lab.cli.ARMS}
        baseline = lab.header("terminal")["binaries"]
        pins = {paths[k]: {entry: v[entry] for entry in ("sha256", "bytes")} for k, v in baseline.items()}
        pins[paths["bolt"]] = CANDIDATE
        node = stage/"node"
        pins[node] = baseline["pi"]["node"]
        extras = {k: stage/k for k in baseline["codex"]["package"]}
        pins.update({p: baseline["codex"]["package"][k] for k, p in extras.items()})
        with patch.object(lab.cli, "pinned", side_effect=lambda path: pins[path].copy()), \
                patch.object(lab.tty, "codex_files", return_value=extras), \
                patch.object(lab.cli, "modules", return_value=baseline["pi"]["modules"]), \
                self.assertRaisesRegex(ValueError, "Wrong CLI"):
            lab.verify_stage(paths, node, stage, 1)

    def test_early_exit_even_with_code_zero_is_incomplete(self):
        with patch.object(lab, "locations", return_value=({}, None)), \
                patch.object(lab, "verify_stage", return_value=lab.registration(CANDIDATE, 1)), \
                patch.object(lab, "conduct", side_effect=SystemExit(0)), redirect_stderr(io.StringIO()), \
                self.assertRaises(ValueError):
            lab.capture(BINARY, None, None, self.root, 1)
        self.assertEqual(lab.read_record(self.root/"failure.json")["stage"], "commands")
        self.assertFalse((self.root/"receipt.json").exists())

    def test_current_version_requires_the_pinned_linux_identity_in_every_header(self):
        from check_release11 import VERSION, EXECUTABLE
        self.assertEqual(lab.ALPHA11["sha256"], EXECUTABLE)
        self.assertEqual(lab.registration(lab.ALPHA11, 1)["version"], "bh " + VERSION)
        for name in lab.DRIVERS:
            data = lab.expected(name, lab.ALPHA11, 1)
            actual = data["binaries"]["bolt"]["version"] if name == "commands" else data["versions"]["bolt"]
            self.assertEqual(actual, "bh " + VERSION)
        with self.assertRaisesRegex(ValueError, "Wrong size"):
            lab.registration(dict(lab.ALPHA11, bytes=1), 1)

    def test_alpha12_linux_identity_in_every_header(self):
        from check_release12 import VERSION, EXECUTABLE
        self.assertEqual(lab.ALPHA12["sha256"], EXECUTABLE)
        for name in lab.DRIVERS:
            data = lab.expected(name, lab.ALPHA12, 1)
            actual = data["binaries"]["bolt"]["version"] if name == "commands" else data["versions"]["bolt"]
            self.assertEqual(actual, "bh " + VERSION)
        with self.assertRaisesRegex(ValueError, "Wrong size"):
            lab.registration(dict(lab.ALPHA12, bytes=1), 1)

    def test_cannot_relabel_historical_bolt(self):
        with self.assertRaises(ValueError):
            lab.registration(lab.header("terminal")["binaries"]["bolt"], 100)


if __name__ == "__main__":
    unittest.main()

"""Offline release tests. Never run the binary, the fixtures or the guest."""
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import archived11
import check_release11 as gate
import audit_sandbox11 as sandbox


class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("release replay ran a program")):
            cls.release = gate.records()

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("release replay ran a program")))

    def test_file_workloads_accept_the_same_relative_cli_folder_only(self):
        import contextlib
        with contextlib.chdir(gate.ROOT), patch.object(gate, "records", return_value=self.release), \
             patch("report_files10.replay", return_value={}), patch("check_release10.cli_check", return_value={}):
            same = gate.LAB.relative_to(gate.ROOT) / "cli"
            proof = gate.audit(cli=same, files=True)
            self.assertIn("files", proof["checked"])
            self.assertIn("cli", proof["checked"])
            for wrong in (None, Path("cli"), same.parent / "files", Path("evidence/alpha10/cli")):
                with self.subTest(choice=wrong), self.assertRaisesRegex(ValueError, "same release"):
                    gate.audit(cli=wrong, files=True)
            with tempfile.TemporaryDirectory() as work:
                symlink = Path(work) / "cli"
                symlink.symlink_to(same.absolute(), target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "same release"):
                    gate.audit(Path(work), cli=symlink, files=True)

    def test_release_can_only_use_the_pinned_source(self):
        source = gate.input_files()
        with patch.object(gate.core.platform, "version_at", return_value="5.0.0-alpha.12"), \
             patch.object(gate.core, "current_inputs", side_effect=AssertionError("used newer sources")):
            self.assertEqual(gate.input_files(), source)
        with patch.object(gate, "read", return_value=b"incomplete"):
            with self.assertRaisesRegex(ValueError, "Changed alpha.11"):
                gate.input_files()
        with patch.object(gate, "EXECUTABLE", "1" * 64), self.assertRaisesRegex(ValueError, "Wrong alpha.11"):
            gate.records()

    def test_no_implicit_or_unpaired_checks(self):
        with self.assertRaisesRegex(ValueError, "Pair --llvm"):
            gate.audit(llvm=Path("ir"))
        with self.assertRaisesRegex(ValueError, "Supply --dist"):
            gate.audit(apps=Path("apps"))
        with self.assertRaisesRegex(ValueError, "Unknown audit"):
            gate.audit(required=["all passed"])
        with patch.object(gate, "records", return_value=self.release):
            with self.assertRaisesRegex(ValueError, "Missing requested checks"):
                gate.audit(required=["capture"])
            report = gate.audit()
        self.assertFalse(report["production_ready"])
        self.assertEqual(report["checked"], {"inputs": gate.INPUTS})
        self.assertEqual(report["not_checked"], sorted(gate.OPTIONAL))
        self.assertEqual(report.pop("evidence_sha256"), gate.sha(gate.encode(report)))

    def test_chat_and_direct_login_use_the_selected_release(self):
        folder = gate.LAB / "terminal"
        tests = dict(catalog="catalog", login="login", goal="chat_goal", repair="chat_repair")
        rows = {}
        for name, driver in tests.items():
            row = rows[name] = json.loads((folder / (name + ".json")).read_bytes())
            self.assertEqual(row["binary"], gate.EXECUTABLE)
            path = gate.ROOT / "scripts" / ("check_" + driver + ".py")
            self.assertEqual(row["script"], archived11.recorder(path))
        login = rows["login"]
        self.assertFalse(login["external_network"] or login["live_login"] or login["real_inference"])
        self.assertTrue(login["empty_path"])
        self.assertEqual((len(login["cases"]), sum(r["release"] for r in login["cases"].values())), (80, 14))
        self.assertEqual(login["local_status"]["entitlement"], "unknown")
        self.assertFalse(login["local_status"]["codex_cli"])
        self.assertTrue(rows["repair"]["protected_inputs"] and rows["repair"]["failed_goal_restored"])
        self.assertEqual(rows["goal"]["mismatched_baseline"], "partial")
        self.assertEqual((rows["catalog"]["files"], rows["catalog"]["pages"]), (8192, 128))

    def test_local_launch_requires_full_matched_release(self):
        import test_bench_local_chat as factory
        source = factory.rows()
        header = dict(source[0], rounds=100, seed=834719, cpus=[0, 1])
        pairs = [dict(source[1], pair=i, order=order)
                 for i, order in factory.lab.schedule(header["rounds"], header["seed"])]
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "launch.jsonl"
        path.write_bytes(factory.seal([header, *pairs, source[-1]]))
        match = gate.local_launch(self.release, path)
        self.assertEqual(match["pairs"], 100)
        self.assertFalse(match["inference"])
        self.assertEqual(match["measured"]["faster"], 100)
        common = {**header["drivers"], self.release.series + "local/launch.jsonl": match["sha256"]}
        bundle = SimpleNamespace(common=common)
        self.assertEqual(gate.local_launch(self.release, path, bundle), match)
        del common["integrations/local/peer.py"]
        with self.assertRaisesRegex(ValueError, "drivers differ"):
            gate.local_launch(self.release, path, bundle)
        path.write_bytes(factory.seal(source))
        with self.assertRaisesRegex(ValueError, "full alpha.11"):
            gate.local_launch(self.release, path)
        with self.assertRaisesRegex(ValueError, "full alpha.11"):
            gate.local_launch(self.release, gate.ROOT / "evidence/development/local-open/launch.jsonl")

    def test_terminal_replay_and_negative_controls(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        folder = Path(tmp) / "proof"
        shutil.copytree(gate.LAB / "runtime", folder)
        proof = sandbox.audit(self.release, folder)
        self.assertEqual(proof["moving_matches"], 4)
        self.assertEqual(proof["checkpoint_turns"], 6)
        self.assertEqual(proof["script_outputs"], 9)
        self.assertEqual(proof["layout"]["cases"], 8)
        self.assertEqual(proof["permissions"]["transitions"], 16)
        self.assertEqual(proof["sandbox"]["guest_runs"], 5)
        for name, path, replacement in [
            ("session", ("draft_restored",), True),
            ("session", ("exits", 0), 0),
            ("walks", ("searches", 0, "opens", ".env"), 1),
            ("streams", ("cases", 0, "script_exits"), [0]),
            ("streams", ("cases", 1, "actions"), ["run", "finish"]),
            ("streams", ("cases", 2, "stdout"), 2048),
            ("streams", ("cases", 3, "exit"), 0),
            ("streams", ("cases", 4, "outcome"), "visible"),
            ("streams", ("cases", 5, "verified"), True),
            ("streams", ("cases", 6, "guest_profile"), "other"),
            ("streams", ("cases", 7, "host_changes"), True),
            ("streams", ("cases", 8, "image"), "other"),
            ("moves", ("rows", 0, "false_absence"), True),
            ("folders", ("decisions",), 19),
            ("layout", ("cases", -1, "verified"), True),
            ("search", ("cases", 0, "refs"), 0),
            ("permissions", ("matrix", "cache_reporting"), "100%"),
            ("refs", ("binary",), "f" * 64),
            ("preview", ("previews",), 23.0),
            ("host", ("inference",), True),
            ("absence", ("absence", "attempts"), 1),
            ("sandbox", ("guest_runs", 0, "attempts"), 0),
        ]:
            with self.subTest(name=name, path=path):
                file = folder / (name + ".json")
                before = file.read_bytes()
                data = target = json.loads(before)
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = replacement
                file.write_bytes(gate.encode(data))
                with self.assertRaises(ValueError):
                    sandbox.audit(self.release, folder)
                file.write_bytes(before)
        (folder / "preview.json").unlink()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            sandbox.audit(self.release, folder)


if __name__ == "__main__":
    unittest.main()

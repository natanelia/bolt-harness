"""Synthetic distribution and 100-round replay. No CLI binaries or captured user data."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import cli10_report as report
import test_revision3_cli as simulation

lab = report.lab


def source_package(root):
    version = lab.VERSION.removeprefix("bh ")
    image = "sha256:" + "1"*64
    fields = f'name = "bolt-harness"\nversion = "{version}"\n'
    files = {
        "Cargo.toml": "[package]\n"+fields, "Cargo.lock": "[[package]]\n"+fields,
        "src/guest.rs": f'const CHECKPOINT_IMAGE: &str = "{image}";\n',
        "src/contract.rs": 'const POLICY: &str = "simulated";\n',
    }
    files["build.rs"] = "".join(f'    "{name}",\n' for name in sorted([*files, "build.rs"]))
    for name, text in files.items():
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    source_id, checker = report.package.check_fingerprint(report.source.current_inputs(root), image, True)
    return dict(schema="bolt.distribution/1", version=version, source_revision="1"*40, build_revision="2"*40,
                checkpoint=True, checker_source=source_id, checker=checker, guest_image=image,
                platform_evidence=report.package.platform_dir(version, True),
                executables={report.LINUX: simulation.CANDIDATE})


def synthetic_study(root, checker):
    directory = root/report.SERIES
    directory.mkdir(parents=True)
    plan = lab.registration(simulation.CANDIDATE, 100)
    lab.save(directory/"plan.json", plan)
    for name in lab.DRIVERS:
        rows = simulation.synthetic(name, 100)
        if name == "edit-task":
            for row in rows[1:-1]:
                if row["arm"] == "bolt":
                    before, after = lab.edit.oracle.texts(row["cycle"])
                    row["artifact"]["receipt"] = lab.edit.oracle.proof(before, after, checker)
        (directory/lab.filename(name)).write_bytes(simulation.reads.serialize(rows))
    data = lab.join(directory, plan)
    lab.save(directory/"receipt.json", lab.receipt(directory, lab.hashes(directory), data))
    return data


class Distribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)/"source"
        cls.build = source_package(cls.root)
        cls.metadata = Path(temp.name)/"BUILD.json"
        cls.study = synthetic_study(cls.root, cls.build["checker"])

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Offline report started a process")))
        self.metadata.write_bytes(lab.cli.encode(self.build))

    def test_launcher_uses_bundle_without_falling_back_on_error(self):
        metadata = self.root / "BUILD.json"
        self.addCleanup(metadata.unlink, missing_ok=True)
        metadata.write_bytes(lab.cli.encode(self.build))
        with patch.object(report, "ROOT", self.root), patch("check_release10.records", side_effect=AssertionError):
            self.assertIn("Source package " + self.build["source_revision"], report.recorded())
            metadata.write_bytes(b"{}")
            with self.assertRaises((KeyError, ValueError)):
                report.recorded()

    def test_launcher_joins_checkout_to_build_and_checker(self):
        saved = SimpleNamespace(version=lab.VERSION.removeprefix("bh "),
                                header={"revision": "a" * 40}, linux=simulation.CANDIDATE,
                                checker=self.build["checker"])
        with patch.object(report, "ROOT", self.root), patch("check_release10.records", return_value=saved):
            text = report.recorded()
            self.assertIn("Controller source " + saved.header["revision"], text)
            self.assertIn("scripted decisions", text)
            self.assertIn("offline warning", text)
            saved.checker = "0" * 64
            with self.assertRaisesRegex(ValueError, "unrelated CLI"):
                report.recorded()
            saved.checker = self.build["checker"]
            saved.linux = dict(saved.linux, bytes=1)
            with self.assertRaisesRegex(ValueError, "CLI executable"):
                report.recorded()

    def test_source_only_cli(self):
        stream = io.StringIO()
        argv = ["cli10_report.py", "--build", str(self.metadata), "--json"]
        with patch.object(report, "ROOT", self.root), patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(stream):
            report.main()
        result = json.loads(stream.getvalue())
        self.assertEqual(result["build"]["linux"], simulation.CANDIDATE)
        self.assertEqual(result["study"]["rounds"], 100)
        self.assertEqual(result["study"]["closest"]["screen_ns"], ["pi"])
        self.assertEqual(result["execution"]["pi_lock_sha256"], lab.PI_LOCK)
        self.assertEqual(set(result["execution"]["launchers"]), set(lab.DRIVERS))
        text = report.render(result)
        self.assertIn("p50 / p95", text)
        self.assertIn("Source fingerprint", text)
        self.assertIn("offline warning", text)

    def test_missing_binary_metadata_or_wrong_distribution(self):
        for key, value in (("checkpoint", 1), ("version", "5.0.0-alpha.9"), ("checker_source", "0"*64),
                           ("checker", "0"*64), ("guest_image", "sha256:"+"a"*64),
                           ("platform_evidence", "evidence/alpha9/platforms/"),
                           ("build_revision", "unknown"), ("executables", {})):
            with self.subTest(key=key), self.assertRaises((ValueError, KeyError)):
                self.metadata.write_bytes(lab.cli.encode(dict(self.build, **{key: value})))
                report.binding(self.root, self.metadata)

    def test_duplicate_build_field(self):
        self.metadata.write_bytes(b'{"version":"shadow",' + lab.cli.encode(self.build)[1:])
        with self.assertRaises(ValueError):
            report.binding(self.root, self.metadata)

    def test_changed_source_invalidates_checker(self):
        contract = self.root/"src/contract.rs"
        original = contract.read_bytes()
        self.addCleanup(contract.write_bytes, original)
        contract.write_bytes(original + b"\n")
        with self.assertRaises(ValueError):
            report.binding(self.root, self.metadata)

    def test_different_executable_or_checker_and_partial_rows(self):
        for path, value in ((("binaries", "bolt", "sha256"), "0"*64), (("binaries", "bolt", "bytes"), 42),
                            (("checker",), "0"*64), (("status",), "partial"), (("study",), "smoke"),
                            (("rounds",), 1), (("closest",), {})):
            data = deepcopy(self.study)
            parent = data
            for key in path[:-1]:
                parent = parent[key]
            parent[path[-1]] = value
            with self.subTest(path=path), patch.object(lab, "audit", return_value=data), \
                    self.assertRaises(ValueError):
                report.report(self.root, self.metadata)

    def test_metadata_change_during_replay(self):
        def replace(path, rounds):
            self.metadata.write_bytes(lab.cli.encode(dict(self.build, source_revision="3"*40)))
            return self.study

        with patch.object(lab, "audit", side_effect=replace), self.assertRaises(ValueError):
            report.report(self.root, self.metadata)

    def test_terminal_host_text_must_be_printable(self):
        study = deepcopy(self.study)
        study["host"]["cpu"] = "invalid\x1b[2J"
        with self.assertRaises(ValueError):
            report.render(dict(study=study, execution={}, build={}))

    def test_changed_raw_data_emits_no_comparison(self):
        path = self.root/report.SERIES/"read-task.jsonl"
        original = path.read_bytes()
        self.addCleanup(path.write_bytes, original)
        path.write_bytes(original[:-1])
        stream = io.StringIO()
        argv = ["cli10_report.py", "--build", str(self.metadata)]
        with patch.object(report, "ROOT", self.root), patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(stream), self.assertRaises(SystemExit):
            report.main()
        self.assertEqual(stream.getvalue(), "")


if __name__ == "__main__":
    unittest.main()

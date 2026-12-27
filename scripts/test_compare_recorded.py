"""Verify the CLI report join separately from each benchmark's raw-record audit."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_platforms as archived
import audit_platforms8 as current
import compare_recorded as recorded
import compare_release9 as latest


class Comparison(unittest.TestCase):
    def setUp(self):
        artifact = dict(sha256="0" * 64, bytes=123)
        host = dict(cpu="test", affinity=[0, 1], quota="200000 100000")
        shared = dict(bwrap="1" * 64, libraries={"libc": "2" * 64})

        def source(name):
            return recorded.bench_cli.digest(Path(__file__).with_name(name))

        tools = {arm: dict(artifact, version="1.0.0") for arm in recorded.NAMES}
        tools["bolt"]["version"] = "bh " + current.VERSION
        tools["pi"].update(node=dict(artifact, version="v20.0.0"), modules=dict(artifact, entries=1))
        drivers = dict(shared, script=source("bench_cli.py"), wait4=source("measure_child.cpp"), launcher="3" * 64)
        self.commands = dict(schema=recorded.bench_cli.SCHEMA, host=host, drivers=drivers,
                             cycles=100, binaries=deepcopy(tools))
        tools["codex"]["package"] = {"rg": artifact}
        versions = {arm: data.pop("version") for arm, data in tools.items()}
        versions["node"] = tools["pi"]["node"].pop("version")
        screen = recorded.bench_first_screen.pss_sources()
        pss_header = screen.pop("pss_header")
        screen.update(deepcopy(shared), runtime={"sh": artifact}, launcher="4" * 64)
        self.screen = dict(schema=recorded.bench_first_screen.SCHEMA, host=deepcopy(host), drivers=screen,
                           environment={}, markers={}, cycles=100, binaries=deepcopy(tools), versions=versions.copy())
        del self.screen["versions"]["node"]
        del tools["agy"], versions["agy"]
        read = dict(deepcopy(drivers), runtime={"sh": artifact, "python": artifact}, launcher="5" * 64,
                    python="Python 3.13.1", bench=source("bench_read_task.py"), tty=source("bench_first_screen.py"),
                    simulated=source("read_task_peer.py"), audit=source("read_task_audit.py"),
                    local=recorded.bench_cli.digest(recorded.ARCHIVE_PEER))
        self.read = dict(schema=recorded.bench_read_task.SCHEMA, host=deepcopy(host), drivers=read,
                         cycles=100, binaries=tools, versions=versions)
        self.edit = deepcopy(self.read)
        self.edit["schema"] = recorded.bench_edit_task.SCHEMA
        self.edit["drivers"].update(edit_script=source("bench_edit_task.py"), edit_worker=recorded.bench_cli.digest(recorded.ARCHIVE_EDIT),
                                    edit_audit=source("edit_task_audit.py"), revision_codec=source("bench_port_session.py"))

        def mock(module, result, function="audit"):
            p = patch.object(module, function, return_value=result)
            self.addCleanup(p.stop)
            return p.start()

        timing = dict(p50=1_000_000, p95=2_000_000)
        flags = {a: dict(wall_ns=timing, maxrss_kib=dict(p50=2560)) for a in recorded.NAMES}
        screen = {a: dict(screen_ns=None if a == "claude" else timing) for a in recorded.NAMES}
        self.linux = artifact.copy()
        self.platform = mock(current, ({}, {"linux-x86_64": self.linux}))
        mock(recorded.bench_cli, (self.commands, {"--help": flags}))
        mock(recorded.bench_first_screen, (self.screen, screen))
        self.usage = {arm: dict(complete=True, sampled=100, pss_kib=dict(p50=1024, p95=2048))
                      for arm in recorded.NAMES}
        self.memory = deepcopy(self.screen)
        self.memory["schema"] = recorded.bench_first_screen.PSS_SCHEMA
        self.memory["drivers"].update(pss_header=pss_header, launcher="6" * 64)
        mock(recorded.bench_first_screen, (self.memory, self.usage), "audit_pss")
        mock(recorded.bench_read_task, (self.read, {a: dict(evidence_ns=timing) for a in tools}))
        self.last = mock(recorded.bench_edit_task, (self.edit, {a: dict(result_ns=timing, artifact_ns=timing) for a in tools}))

    def test_tabulate_only_measured_conditions(self):
        lines = recorded.report(current).splitlines()
        self.platform.assert_called_once_with()
        self.assertIn("Bolt 5.0.0-alpha.8", lines[0])
        self.assertIn("evidence/alpha8/cli", lines[-1])
        self.assertIn("1.00/2.00", lines[2])
        self.assertIn("Antigravity", lines[4])
        self.assertEqual(lines[4].count("—"), 2)
        self.assertIn("Claude Code", lines[5])
        self.assertEqual(lines[5].count("—"), 1)
        self.assertIn("Bolt 2.50", "\n".join(lines))
        self.last.assert_called_once_with(current.LAB / "cli/edit-task.jsonl")

    def test_archive_requires_explicit_request_on_a_newer_release(self):
        self.commands["binaries"]["bolt"]["version"] = "bh " + archived.VERSION
        for header in (self.screen, self.memory, self.read, self.edit):
            header["versions"]["bolt"] = "bh " + archived.VERSION
        with patch.object(archived, "version_at", return_value=current.VERSION), \
                patch.object(archived, "audit", return_value=self.platform.return_value) as audit, \
                patch("builtins.print") as output:
            with self.assertRaisesRegex(SystemExit, current.VERSION):
                recorded.main([])
            output.assert_not_called()
            audit.assert_not_called()
            recorded.main(["--recorded-alpha7"])
            audit.assert_called_once_with()
            self.last.assert_called_once_with(archived.LAB / "cli/edit-task.jsonl")
            table, = output.call_args.args
            self.assertIn("Bolt 5.0.0-alpha.7", table)
            self.assertIn("evidence/alpha7/cli", table)
            self.assertNotIn("alpha.8", table)

    def test_missing_current_evidence_cannot_fall_back(self):
        with patch.object(archived, "version_at", return_value=current.VERSION), \
                patch.object(archived, "audit") as archive, patch("builtins.print") as output:
            for unavailable in (self.platform, self.last):
                with self.subTest(unavailable=unavailable), patch.object(unavailable, "side_effect", FileNotFoundError):
                    with self.assertRaisesRegex(SystemExit, current.VERSION):
                        recorded.main([])
                    output.assert_not_called()
                    archive.assert_not_called()

    def test_release_comes_from_matching_manifests(self):
        with patch.object(archived, "version_at", return_value=archived.VERSION):
            self.assertIs(recorded.select_release(False), archived)
        with patch.object(archived, "version_at", return_value="5.0.0-alpha.9"):
            self.assertIs(recorded.select_release(False), current)
            self.assertIs(recorded.select_release(True), archived)
        for problem in (FileNotFoundError, ValueError, "5.0.0-alpha.11"):
            with self.subTest(problem=problem), patch.object(archived, "version_at", side_effect=[problem]), \
                    self.assertRaisesRegex(SystemExit, "Cargo.lock"):
                recorded.main([])
        self.platform.assert_not_called()

    def test_development_replays_only_pinned_historical_peer(self):
        with patch.object(archived, "version_at", return_value="5.0.0-alpha.10"):
            self.assertIs(recorded.cli_release(), latest)
        self.assertEqual(recorded.bench_cli.digest(recorded.ARCHIVE_PEER),
                         "572a37382c0b1cfb70ff8f089f42a9d1270a2324ebb512a9d2689bcad526a7ac")
        self.read["drivers"]["local"] = "9" * 64
        with self.assertRaisesRegex(ValueError, "measurement sources"):
            recorded.same_tools(self.read, self.commands)

    def test_latest_and_named_archive_dispatch(self):
        with patch.object(archived, "version_at", return_value=latest.VERSION):
            self.assertIs(recorded.cli_release(), latest)
            self.assertIs(recorded.cli_release("alpha8"), current)
            self.assertIs(recorded.cli_release("alpha7"), archived)
            with patch.object(latest, "audit", side_effect=FileNotFoundError), patch("builtins.print") as display:
                with self.assertRaisesRegex(SystemExit, latest.VERSION):
                    recorded.main([])
                self.platform.assert_not_called()
                display.assert_not_called()
                recorded.main(["--recorded-alpha8"])
                self.platform.assert_called_once_with()
                self.assertIn(current.VERSION, display.call_args.args[0])
        with patch.object(archived, "version_at", return_value=archived.VERSION), self.assertRaises(ValueError):
            recorded.cli_release("alpha8")

    def test_latest_table_requires_its_own_executable(self):
        record = dict(revision="d" * 40, mcp_verified=True), {"linux-x86_64": self.linux}
        with patch.object(latest, "audit", return_value=record):
            with self.assertRaisesRegex(ValueError, "different Bolt build"):
                recorded.report(latest)
            self.commands["binaries"]["bolt"]["version"] = "bh " + latest.VERSION
            for header in (self.screen, self.memory, self.read, self.edit):
                header["versions"]["bolt"] = "bh " + latest.VERSION
            text = recorded.report(latest)
        self.assertIn("Bolt " + latest.VERSION, text)
        self.assertIn("Antigravity registration only", text)
        self.last.assert_called_once_with(latest.LAB / "cli/edit-task.jsonl")
        self.platform.assert_not_called()

    def test_consistent_scenarios_still_have_to_match_the_audited_build(self):
        for key in ("sha256", "bytes"):
            with self.subTest(key=key), patch.dict(self.linux, {key: 7}), self.assertRaisesRegex(ValueError, "build"):
                recorded.report(current)
        self.last.assert_not_called()

    def test_missing_memory_stays_unavailable(self):
        self.usage["pi"].update(complete=False, sampled=98)
        rows = recorded.report(current).splitlines()
        self.assertTrue(any("Pi" in row and "98/100" in row and "—" in row for row in rows))
        self.assertTrue(any("Bolt" in row and "1.00/2.00" in row and "100/100" in row for row in rows))

    def test_mixed_identities_are_rejected(self):
        for row, key in ((self.commands["binaries"]["bolt"], "sha256"),
                         (self.screen["binaries"]["pi"]["node"], "bytes"),
                         (self.edit["binaries"]["pi"]["modules"], "entries"),
                         (self.read["versions"], "node"),
                         (self.read["binaries"]["codex"]["package"], "rg"),
                         (self.read["binaries"]["claude"], "sha256"),
                         (self.memory["binaries"]["bolt"], "sha256"), (self.edit, "cycles")):
            with self.subTest(key=key), patch.dict(row, {key: 7}), self.assertRaises(ValueError):
                recorded.report(current)

    def test_missing_last_file_cannot_give_a_partial_table(self):
        self.last.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            recorded.report(current)

    def test_changed_collector_or_scenario_source(self):
        for head, keys in ((self.commands, ("script", "wait4")),
                           (self.screen, ("helper", "script", "reader")),
                           (self.memory, ("pss_header",)),
                           (self.read, ("script", "wait4", "bench", "tty", "simulated", "local", "audit")),
                           (self.edit, ("edit_script", "edit_worker", "edit_audit", "revision_codec"))):
            for key in keys:
                with self.subTest(key=key), patch.dict(head["drivers"], {key: "9" * 64}), self.assertRaises(ValueError):
                    recorded.report(current)
        with patch.dict(self.screen["drivers"], pss_header="1" * 64), self.assertRaises(ValueError):
            recorded.same_tools(self.screen, self.commands)

    def test_mixed_machines_or_runtime_dependencies(self):
        for row, key in ((self.screen["host"], "affinity"), (self.memory["host"], "quota"),
                         (self.read["host"], "cpu"), (self.edit["drivers"], "bwrap"),
                         (self.read["drivers"]["libraries"], "libc"),
                         (self.memory["drivers"]["runtime"], "sh"), (self.edit["drivers"]["runtime"], "python"),
                         (self.read["drivers"], "launcher"), (self.edit["drivers"], "python")):
            with self.subTest(key=key), patch.dict(row, {key: "different"}), self.assertRaises(ValueError):
                recorded.report(current)
        # An internally consistent edit/read pair can still use a different
        # shell from the first-screen and memory captures.
        for header in (self.read, self.edit):
            header["drivers"]["runtime"]["sh"] = dict(sha256="9" * 64, bytes=123)
        with self.assertRaisesRegex(ValueError, "terminal dependencies"):
            recorded.report(current)


class ReleaseIdentity(unittest.TestCase):
    def test_membership_and_mcp_must_match_before_replay(self):
        target = dict(sha256="c" * 64, bytes=123)
        report = dict(version=latest.VERSION, build_revision="d" * 40, targets={"linux-x86_64": target})
        clients = latest.audit_addons.quickstart(target["sha256"], version=latest.VERSION)
        tools = {c["arm"]: dict(version=c["version"], sha256=c["sha256"]) for c in clients}
        pi, = [c for c in clients if c["arm"] == "pi"]
        tools["pi"].update(node=dict(sha256=pi["node_sha256"], version=pi["node"]),
                           modules=dict(sha256=pi["tree_sha256"]))
        encode = recorded.bench_cli.encode
        with TemporaryDirectory() as home, patch.object(latest, "LAB", Path(home)), \
                patch.object(latest.check_alpha9, "audit", return_value=report):
            folder = Path(home) / "cli"
            folder.mkdir()
            for name in latest.FILES:
                (folder / (name + ".jsonl")).touch()
            commands = folder / "commands.jsonl"
            path = folder / "mcp.jsonl"
            commands.write_bytes(encode(dict(binaries=tools)))
            path.write_bytes(b"".join(map(encode, clients)))
            header, builds = latest.audit()
            self.assertEqual(header["revision"], report["build_revision"])
            self.assertEqual(builds, report["targets"])
            with patch.dict(tools["pi"]["node"], sha256="e" * 64), self.assertRaises(ValueError):
                commands.write_bytes(encode(dict(binaries=tools)))
                latest.audit()
            commands.write_bytes(encode(dict(binaries=tools)))
            changed = deepcopy(clients)
            changed[0]["checks"][0]["receipt_match"] = 1
            path.write_bytes(b"".join(map(encode, changed)))
            with self.assertRaises(ValueError):
                latest.audit()
            path.write_bytes(b"".join(map(encode, clients)))
            (folder / "edit-task.jsonl").unlink()
            with self.assertRaises(OSError):
                latest.audit()


if __name__ == "__main__":
    unittest.main()

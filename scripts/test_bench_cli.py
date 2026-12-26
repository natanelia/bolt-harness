"""Offline controls for process timing, comparison order, isolation and replay."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import bench_cli as cli


VERSIONS = dict(bolt="bh 5.0.0-alpha.7", codex="codex-cli 0.172.0-alpha.2",
                agy="1.6.4", claude="2.1.358 (Claude Code)", pi="1.12.0")
STATS = dict(wall_ns=300, cpu_us=1, maxrss_kib=10, minor_faults=12,
             voluntary_switches=0, forced_switches=1)


def result(arm, flag, stats=STATS):
    if flag == "--version":
        text = VERSIONS[arm]
    else:
        text = "\n".join(cli.HELP[arm]) + "\n" + ("example\n" * 130)
    output = (text+"\n").encode()
    if (arm, flag) == ("agy", "--help"):
        return 0, b"", output + cli.encode(stats)
    return 0, output, cli.encode(stats)


class Execution(unittest.TestCase):
    def test_balanced_positions_and_predecessors(self):
        rounds = list(cli.order(100))
        self.assertEqual(rounds, list(cli.order(100)))
        self.assertEqual([n for n, _ in rounds], list(range(101)))
        cases = {(a, f) for a in cli.ARMS for f in cli.FLAGS}
        positions, preceding = Counter(), Counter()
        for cycle, order in rounds:
            self.assertEqual(set(order), cases)
            self.assertEqual(len(order), 10)
            if cycle:
                positions.update(enumerate(order))
                preceding.update(zip(order, order[1:]))
        self.assertEqual((len(positions), set(positions.values())), (100, {10}))
        self.assertEqual((len(preceding), set(preceding.values())), (90, {10}))
        for n in (0, 5, 9, 101, 510, True):
            self.assertFalse(cli.valid_cycles(n))

    def test_exact_argv_and_no_host_home_or_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in ("measure", "program", "node"):
                (root/name).touch()
            for arm in cli.ARMS:
                argv = cli.sandbox(arm, root/"program", ["--help"], launcher=root/"measure")
                self.assertEqual(argv[-4:], ["--", "/measure", "/app/"+("bh" if arm=="bolt" else arm), "--help"])
                self.assertIn("--unshare-all", argv)
                self.assertIn("--clearenv", argv)
                self.assertFalse(any(x in argv for x in ("--share-net", "--bind", "--dev-bind", str(root))))
                self.assertEqual([argv[i+1] for i,k in enumerate(argv) if k=="--tmpfs"], ["/tmp","/home","/work"])
                self.assertIn("/home/bench", argv)
                self.assertIn("--new-session", argv)
                self.assertNotIn("--new-session", cli.sandbox(arm, root/"program", tty=True))
            entry = root/cli.PI
            entry.parent.mkdir(parents=True)
            entry.touch()
            argv = cli.sandbox("pi", entry, ["--version"], launcher=root/"measure", node=root/"node")
            self.assertEqual(argv[-5:], ["--", "/measure", "/app/node", "/pi/"+cli.PI.as_posix(), "--version"])
            self.assertIn(str(root/"node_modules"), argv)
            self.assertNotIn(str(root), argv)
            self.assertIn("PI_OFFLINE", argv)
            with self.assertRaises(ValueError):
                cli.sandbox("pi", root/"program", node=root/"node")
            before = cli.modules(entry)
            (entry.parent/"cli-runtime.js").write_text("changed")
            self.assertNotEqual(before["sha256"], cli.modules(entry)["sha256"])
            (entry.parent/"external").symlink_to(root/"program")
            with self.assertRaisesRegex(ValueError, "External"):
                cli.modules(entry)

    def test_separate_outputs_and_accounting(self):
        for arm in cli.ARMS:
            for flag in cli.FLAGS:
                code, out, err = result(arm, flag)
                values, version = cli.measured(code, out, err, arm, flag)
                self.assertEqual(version, VERSIONS[arm] if flag=="--version" else None)
                self.assertEqual(values["wall_ns"], STATS["wall_ns"])
                expected = "stderr" if (arm, flag)==("agy", "--help") else "stdout"
                self.assertEqual(values["stream"], expected)
                for bad in [(1, out, err), (0, out, err[:-1]), (0, b"", cli.encode(STATS)),
                            (0, out, b"noise\n"+err), result(arm, flag, dict(STATS, cpu_us=False)),
                            result(arm, flag, dict(STATS, wall_ns=0))]:
                    with self.subTest(arm=arm, flag=flag), self.assertRaises(ValueError):
                        cli.measured(*bad, arm, flag)
                wrong = "codex" if arm=="bolt" else "bolt"
                with self.assertRaises(ValueError):
                    cli.measured(*result(wrong, flag), arm, flag)

    def test_bound_both_pipes_and_timeout(self):
        # Use a child with no dependencies on any installed coding tool.
        def child(source, timeout=3):
            return cli.capture([sys.executable, "-I", "-c", source], timeout=timeout)
        code, out, err = child("import os;os.write(2,b'e'*90000);os.write(1,b'x'*90000)")
        self.assertEqual((code, len(out), len(err)), (0, 90000, 90000))
        for fd in (1, 2):
            with self.assertRaisesRegex(ValueError, "Output limit"):
                child(f"import os;os.write({fd},b'x'*140000)")
        with self.assertRaises((ValueError, subprocess.TimeoutExpired)):
            child("import time; time.sleep(3)", timeout=0.25)


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name)/"test.jsonl"
        fake = "a"*64
        tools = {arm: dict(bytes=200, sha256=fake) for arm in cli.ARMS}
        driver = dict.fromkeys(("script", "launcher", "wait4", "bwrap"), fake)
        driver["libraries"] = dict.fromkeys(cli.LIBRARIES, fake)
        samples = Counter()

        def launch(command):
            arm, flag = command
            samples[arm, flag] += 1
            ns = 999999 if samples[arm, flag]==1 else 100*samples[arm, flag]
            return result(arm, flag, dict(STATS, wall_ns=ns))

        def sandbox(arm, path, args, **kwargs):
            return arm, args[0]

        def identities(*args):
            return {arm: dict(tool) for arm, tool in tools.items()}, driver

        with patch.object(cli, "identities", identities), patch.object(cli, "sandbox", sandbox), \
                patch.object(cli, "isolated", launch), patch.object(cli, "host", return_value=dict(
                    machine="x86_64", os="Linux")), patch.object(cli, "environment",
                    side_effect=[{"time_ns":1}, {"time_ns":2}]), self.file.open("xb") as out:
            cli.benchmark(dict.fromkeys(cli.ARMS), None, 3, None, out)
        self.rows = [json.loads(line) for line in self.file.read_bytes().splitlines()]

    def test_warmup_excluded_from_every_percentile(self):
        _, stats = cli.audit(self.file)
        for flag in cli.FLAGS:
            for arm in cli.ARMS:
                self.assertEqual(stats[flag][arm]["wall_ns"], dict(n=3, p50=300, p95=400))

    def reject(self, rows):
        data = b"".join(map(cli.encode, rows[:-1]))
        # Recompute the outer digest to exercise independent validation too.
        last = dict(rows[-1], records_sha256=hashlib.sha256(data).hexdigest())
        self.file.write_bytes(data+cli.encode(last))
        with self.assertRaises(ValueError):
            cli.audit(self.file)

    def test_mixed_and_missing_results(self):
        head, *rows, tail = self.rows
        data = self.file.read_bytes()
        for bad in (data + b"{}", data[:-1], data.replace(b"a"*64, b"b"*64, 1)):
            self.file.write_bytes(bad)
            with self.assertRaises(ValueError):
                cli.audit(self.file)
        self.reject([head, *rows[1:], tail])
        self.reject([head, rows[1], rows[0], *rows[2:], tail])
        for defect in (dict(arm="other"), dict(cycle=3), dict(position=0), dict(exit=2),
                       dict(wall_ns=False), dict(cpu_us=-1), dict(maxrss_kib=0),
                       dict(output_sha256="e"*64), dict(output_bytes=cli.LIMIT+1),
                       dict(stream="other"), dict(flag="--login")):
            with self.subTest(defect=defect):
                self.reject([head, *rows[:11], dict(rows[11], **defect), *rows[12:], tail])
        for defect in (dict(cycles=100), dict(arms=["bolt"]), dict(warmups=0), dict(environment={}),
                       dict(binaries={**head["binaries"], "pi": dict(head["binaries"]["pi"], version="1.2.3")})):
            self.reject([dict(head, **defect), *rows, tail])
        self.reject([head, *rows, dict(tail, summary={})])
        for data in (b"x"*(cli.LIMIT+1), cli.encode(head), b"", b"{}"):
            self.file.write_bytes(data)
            with self.assertRaises(ValueError):
                cli.audit(self.file)


if __name__ == "__main__":
    unittest.main()

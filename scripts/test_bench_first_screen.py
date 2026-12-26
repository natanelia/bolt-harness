"""Offline first-screen controls. No CLI executable, external account or PTY is needed."""
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest

import bench_first_screen as screen
from bench_first_screen import cli


def frame(ns, data):
    return struct.pack("<QI", ns, len(data)) + data


def observe(arm, payload, commands=b"X\x00\x00"):
    """Feed known PTY read boundaries to the same collector as a real trial."""
    read, write = os.pipe()
    with os.fdopen(read, "rb") as source:
        with os.fdopen(write, "wb") as sink:
            sink.write(payload)
        receipt = dict(replies=len(commands)//3 - 1, stop_ns=90, wait4_maxrss_kib=64)
        proc = SimpleNamespace(stdout=source, stdin=io.BytesIO(), returncode=0,
                               communicate=lambda timeout: (b"", cli.encode(receipt)))
        parsed = screen.collect(proc, arm)
        if proc.stdin.getvalue() != commands:
            raise AssertionError("Unexpected reply sent to the PTY controller")
        return parsed


class Terminal(unittest.TestCase):
    def test_title_concealment_erasure_and_partial_updates_do_not_count(self):
        grid = screen.Screen()
        banner = b"Welcome to Codex"
        for data in (b"\x1b]0;" + banner + b"\x07", b"\x1b[8m" + banner + b"\x1b[28m",
                     banner + b"\x1b[2K", banner + b"\x1b[2J", b"\x1b[?2026h" + banner):
            grid.feed(data)
            self.assertEqual(screen.visible("codex", grid), (False, False))
        grid.feed(b"\x1b[?2026l")
        self.assertEqual(screen.visible("codex", grid), (True, False))
        grid.feed(b"\r\x1b[2K\x1b[38;5;8mWelcome\x1b[9Gto\x1b[12GCodex")
        self.assertEqual(screen.visible("codex", grid), (True, False))

    def test_only_supported_queries_get_replies_even_when_fragmented(self):
        grid = screen.Screen()
        commands = []
        data = b"\x1b[4;7H\x1b[6n\x1b]11;?\x07\x1b]0;\x1b[c\x07\x1b[?u\x1b[c"
        for byte in data:
            commands.extend(grid.feed(bytes([byte])))
        self.assertEqual(commands, [b"P\x04\x07", b"K\x00\x00", b"A\x00\x00"])
        with self.assertRaises(ValueError):
            grid.feed(b"\x1b[" + b"1"*130)

    def test_first_control_intro_and_complete_prompt_are_distinct(self):
        intro = b"Bolt 0.0.0 private patches checkout untouched"
        end = b"\r\nNo files selected.\r\n/help commands\r\nEnter submit\r\nask "
        arrow = "›".encode()
        payload = frame(1, b"\x1b[6n") + frame(8, intro) + frame(15, end + arrow[:1]) + frame(16, arrow[1:])
        row = observe("bolt", payload, b"P\x01\x01X\x00\x00")
        self.assertEqual((row["first_byte_ns"], row["intro_ns"], row["screen_ns"]), (1, 8, 16))
        self.assertIsNone(row["diagnostic_ns"])

    def test_all_gates_and_blocked_claude(self):
        for arm, rule in screen.MARKERS.items():
            intro = "\r\n".join(rule["intro"]).encode()
            gate = "\r\n".join(rule["gate"]).encode()
            payload = frame(10, intro) + frame(11, b"\r\n\x1b[?2026h" + gate)
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                observe(arm, payload)
            row = observe(arm, payload + frame(15, b"\x1b[?2026l"))
            expected = (None, 15) if arm == "claude" else (15, None)
            self.assertEqual((row["screen_ns"], row["diagnostic_ns"]), expected)

    def test_unexpected_claude_setup_and_bad_frames_stop(self):
        for raw in (frame(1, b"Welcome to Claude Code. Choose the text style"),
                    frame(1, b"bad")[:-1], frame(2, b"a")+frame(1, b"b"),
                    struct.pack("<QI", 1, 4097), frame(0, b"a")):
            with self.assertRaises(ValueError):
                observe("claude", raw)


class Isolation(unittest.TestCase):
    def test_only_named_package_files_and_synthetic_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in ("bin/codex", "config.toml", "measure", *screen.CODEX_PARTS):
                (root/name).parent.mkdir(exist_ok=True)
                (root/name).touch()
            metadata = dict(layoutVersion=1, entrypoint="bin/codex", execServer="bin/codex-exec-server",
                            resourcesDir="codex-resources", pathDir="codex-path")
            spec = root/"codex-package.json"
            spec.write_text(json.dumps(metadata))
            screen.profile(root)
            args = screen.terminal_command("codex", root/"bin/codex", None, root/"measure")
            for key in ("--unshare-all", "--die-with-parent", "--clearenv", str(root/"passwd"), "xterm-256color"):
                self.assertIn(key, args)
            self.assertNotIn(str(root), args)
            self.assertNotIn(str(root/"config.toml"), args)
            self.assertEqual(args[-3:], ["--", "/measure", "/app/bin/codex"])
            spec.write_text(json.dumps(dict(metadata, pathDir=".")))
            with self.assertRaises(ValueError):
                screen.codex_files(root/"bin/codex")

    def test_balanced_order(self):
        positions, prior = Counter(), Counter()
        for cycle, row in screen.order(10):
            self.assertEqual(set(row), set(cli.ARMS))
            if cycle:
                positions.update(enumerate(row))
                prior.update(zip(row, row[1:]))
        self.assertEqual((len(positions), set(positions.values())), (25, {2}))
        self.assertEqual((len(prior), set(prior.values())), (20, {2}))


def fixture():
    digest = "0"*64
    item = dict(bytes=1, sha256=digest)
    binaries = {arm: item.copy() for arm in cli.ARMS}
    binaries["codex"]["package"] = dict.fromkeys(screen.CODEX_PARTS, item)
    drivers = dict.fromkeys(("script", "helper", "bwrap", "reader", "launcher"), digest)
    drivers.update(libraries=dict.fromkeys(cli.LIBRARIES, digest),
                   runtime=dict.fromkeys(screen.runtime_files(Path(".")), item))
    head = dict(schema=screen.SCHEMA, scope=screen.SCOPE, cycles=1, warmups=1, seed=cli.SEED,
                markers=screen.MARKERS, host=dict(machine="x86_64", os="Linux"),
                environment={arm: screen.terminal_env(arm, "/run/user/42") for arm in cli.ARMS},
                versions=dict(bolt="bh 1.2.3", codex="codex-cli 1.2.3", agy="1.2.3",
                              claude="1.2.3 (Claude Code)", pi="1.2.3"),
                start=dict(time_ns=1), binaries=binaries, drivers=drivers)
    rows = [head]
    samples = screen.groups()
    for cycle, sequence in screen.order(1):
        for position, arm in enumerate(sequence):
            blocked = arm == "claude"
            final = 10 if cycle else 60
            row = dict(arm=arm, position=position, cycle=cycle, first_byte_ns=1, intro_ns=5, frames=3,
                       kind=screen.MARKERS[arm]["kind"], replies=0, bytes=123, prefix_sha256=digest,
                       diagnostic_ns=final if blocked else None, screen_ns=None if blocked else final,
                       stop_ns=90, wait4_maxrss_kib=20)
            rows.append(row)
            if cycle:
                samples[arm].append(row)
    rows.append(dict(end=dict(time_ns=2), summary=screen.summary(samples)))
    return rows


class Replay(unittest.TestCase):
    def test_recompute_and_reject_substituted_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.jsonl"

            def check(rows):
                body = b"".join(map(cli.encode, rows[:-1]))
                path.write_bytes(body + cli.encode(dict(rows[-1], records_sha256=hashlib.sha256(body).hexdigest())))
                return screen.audit(path)[1]

            result = check(fixture())
            self.assertIsNone(result["claude"]["screen_ns"])
            self.assertEqual(result["bolt"]["screen_ns"], dict(n=1, p50=10, p95=10))
            for change in ("package", "diagnostic", "ordering", "summary", "timing"):
                rows = fixture()
                if change == "package":
                    rows[0]["binaries"]["codex"]["package"].clear()
                elif change == "diagnostic":
                    next(r for r in rows if r.get("arm") == "claude").update(screen_ns=50)
                elif change == "ordering":
                    rows[2], rows[3] = rows[3], rows[2]
                elif change == "summary":
                    rows[-1]["summary"]["bolt"]["screen_ns"]["p50"] = 60
                else:
                    rows[1]["stop_ns"] = 1
                with self.subTest(change=change), self.assertRaises(ValueError):
                    check(rows)


if __name__ == "__main__":
    unittest.main()

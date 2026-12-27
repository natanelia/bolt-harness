"""Synthetic closure tests, with no Bolt process or measured time intervals."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bench_welcome as historical
import bench_welcome10 as bench
from test_bench_welcome import counters


class Welcome10(unittest.TestCase):
    def test_historical_identities_only_replay_as_a_complete_set(self):
        old = dict(bench.ARCHIVE, schema=bench.HISTORICAL[1])
        bench.check(old, replay=True)
        with self.assertRaises(ValueError):
            bench.check(old)
        with self.assertRaises(ValueError):
            bench.check(dict(old, schema=bench.CONTINUOUS), replay=True)
        with self.assertRaises(ValueError):
            bench.check(dict(bench.PROTOCOL, schema=bench.HISTORICAL[0]), replay=True)
        for component in ("terminal", "driver", "script"):
            mixed = dict(old, **{component: bench.PROTOCOL[component]})
            with self.assertRaises(ValueError):
                bench.check(mixed, replay=True)

    def test_whole_transcripts_and_historical_isolation(self):
        revision = "f" * 64
        self.assertEqual(historical.SCHEMA, "bolt.welcome/1")
        self.assertEqual(historical.CONTINUOUS, "bolt.welcome/2")
        old = historical.expected(revision, "5.0.0-alpha.9")
        self.assertEqual(old, bench.expected(revision, "5.0.0-alpha.9"))
        new = bench.expected(revision, "5.0.0-alpha.10")
        self.assertNotIn(b"/login", old[0])
        self.assertIn(b"New chat", new[0])
        self.assertIn(b"What should we build?", new[0])
        self.assertIn("gpt-6.2-sol · project".encode(), new[0])
        self.assertIn(b"Ask Bolt to build, fix, or explain", bench.READY)
        self.assertIn("Enter ↵".encode(), bench.READY)
        self.assertIn(b"/login", new[0])
        self.assertNotIn(b"Checks", new[0])
        self.assertIn(b"Checks", new[1])
        self.assertEqual(bench.READY.count(("─" * 87).encode()), 2)
        self.assertEqual(bench.READY.count(b"\r\r\n"), 4)
        self.assertTrue(bench.READY.endswith(b"\x1b[3A\r\x1b[3C"))
        archived = bench.archived_expected(revision, "5.0.0-alpha.10")
        self.assertEqual((new[0], new[2]), (archived[0], archived[2]))
        self.assertIn(b"No task limit", new[1])
        self.assertIn(b"patches will be unverified", new[1])
        self.assertNotIn(b"12 decisions", new[1])
        for before, after in zip(old[1:], archived[1:], strict=True):
            command, body = before.removeprefix(bench.ECHO9).removesuffix(historical.READY).split(b"\r\n", 1)
            echo, result = after.removesuffix(bench.READY).split(b"\r\n", 1)
            self.assertEqual(echo, b"\r\x1b[1A\x1b[J\x1b[?2004l  \x1b[2m" + command + b"\x1b[0m")
            self.assertEqual(result, body)
        self.assertEqual([hashlib.sha256(part).hexdigest() for part in (*old, *archived)], [
            "f65afaf431e986461428f077c5ac34df641a6a5e938af64d4772bd09f1fdfeca",
            "5b8461651f656b6793d931b8be852229b67101230dcf6a242b14b92f381e16ce",
            "28c2197ebb1fd4ce09e7624fae2e9759b5311b7871f68c920da068a240871fbb",
            "1b44751385659217f7ca8b08f6c59d9c128af59aaa5b2d684cc5eb7dfd257d32",
            "23852aad663f32e08f69c04019893566ec96cfd77a3a2a798e1407e2c55f79f2",
            "571476d6cdc83fe83f981a9bf696ff47c2fc8be8e4c5e3d7865c472091039cc8",
        ])
        with self.assertRaises(ValueError):
            bench.expected(revision, "5.0.0-alpha.11")
        with self.assertRaises(ValueError):
            bench.visit(Path("unknown-0"), None, "chat", revision)

    def test_prompt_delivery_waits_for_the_final_cursor_byte(self):
        # Split each reply inside the final terminal instruction. Exercise
        # the real bounded receive loop with no process, fd or wall clock.
        for d, release in [(bench._driver, "5.0.0-alpha.9"), (bench._trial, "5.0.0-alpha.10")]:
            for part in bench.expected("f" * 64, release):
                with (patch("check_chat.time.monotonic", return_value=0),
                      patch("check_chat.select.select", return_value=([53], [], [])),
                      patch("check_chat.os.read", side_effect=[part[:-1], part[-1:]]) as read):
                    self.assertEqual(d.read_prompt(53), part)
                    self.assertEqual(read.call_count, 2)

    def capture(self, root, continuous, damage=None):
        path = root / "welcome.jsonl"
        drivers = dict(control=bench._driver, trial=bench._trial)

        @contextmanager
        def terminal(exe, home, args):
            arm = exe.name.split("-")[0]
            d = drivers[arm]
            revision = d.version(home / "project", [d.FILE])
            replies = list(bench.expected(revision, bench.RELEASES[arm]))
            if damage and arm == "trial":
                index, before, after = damage
                self.assertIn(before, replies[index])
                replies[index] = replies[index].replace(before, after)
            ticks = iter([12, 20, 23] if continuous else [12, 14, 16, 20, 23])
            events = []

            def receive(_, marker):
                self.assertEqual(marker, historical.READY if arm == "control" else bench.READY)
                events.append("prompt")
                return replies.pop(0)

            with patch.object(d, "receive", receive), \
                    patch.object(d, "send", lambda _, data: events.append(data)), \
                    patch.object(d, "monotonic_ns", lambda: events.append("tick") or next(ticks)), \
                    patch.object(d, "snapshot", lambda p: events.append("sample") or counters(p)):
                yield None, None, 10
            if continuous:
                self.assertEqual(events, ["prompt", "tick", b"/read fee.py\r", "prompt", "tick",
                                          b"/view fee.py\r", "prompt", "tick", "sample", b"/exit\r"])
            self.assertFalse(replies)

        host = dict(platform=["Linux", "test", "x86_64"], quota=None, cpu="test")
        with ExitStack() as stack:
            for d in drivers.values():
                stack.enter_context(patch.object(d, "terminal", terminal))
                stack.enter_context(patch.object(d, "host_info", return_value=host))
                stack.enter_context(patch.object(d, "ambient", return_value={"time_ns": 42}))
            bench.measure(dict(control=bench.DRIVER, trial=Path(bench.__file__)),
                          1, 1, root, path, continuous)
        return path

    def test_capture_replay_and_pins(self):
        for continuous in (False, True):
            with self.subTest(continuous=continuous), tempfile.TemporaryDirectory() as folder:
                path = self.capture(Path(folder), continuous)
                rows = [json.loads(row) for row in path.read_bytes().splitlines()]
                h = rows[0]
                self.assertEqual(h["schema"], bench.CONTINUOUS if continuous else bench.SCHEMA)
                self.assertEqual(h["script"], historical.digest(Path(bench.__file__)))
                self.assertEqual(h["driver"], historical.digest(Path(historical.__file__)))
                self.assertEqual(h["terminal"], historical.digest(bench.DRIVER.with_name("check_chat.py")))
                self.assertEqual(h["releases"], bench.RELEASES)
                groups = bench.audit(path, require_continuous=continuous)
                self.assertEqual(len(groups), 6)
                for (_, arm), (sample,) in groups.items():
                    self.assertEqual(sample["release"], bench.RELEASES[arm])
                    self.assertEqual(sample.get("elapsed_ns"), 13 if continuous else None)
                    self.assertEqual("prompt" in sample, not continuous)
                with self.assertRaises(ValueError):
                    historical.audit(path)
                other = "trial" if rows[1]["arm"] == "control" else "control"
                wrong = bench.RELEASES[other]
                swapped = dict(release=wrong, transcript=bench.transcript(bench.expected(h["revision"], wrong)))
                for i, change in [(0, dict(script=h["driver"])), (0, dict(driver="0"*64)),
                                  (0, dict(releases={})), (0, dict(schema=historical.SCHEMA)),
                                  (0, dict(terminal="0"*64)), (0, dict(tty=[12, 42])),
                                  (0, dict(cwd_name="tmp")), (1, swapped), (4, dict(transcript="0"*64))]:
                    changed = rows.copy()
                    changed[i] = dict(changed[i], **change)
                    path.write_bytes(b"".join(json.dumps(r).encode() + b"\n" for r in changed))
                    with self.assertRaises(ValueError):
                        bench.audit(path)

    def test_both_clocks_reject_different_terminal_bytes(self):
        for continuous in (False, True):
            for change in [(0, b"/login", b"/logon"), (0, b"project", b"other"),
                           (0, b"\r\r\n", b"\r\n"), (0, b"\x1b[3A", b"\x1b[1A"),
                           (0, b"New chat", b"Session"), (0, b"Ask Bolt", b"Ask"),
                           (0, b"Enter", b"Send"), (0, b"\x1b[89G", b"\x1b[90G"),
                           (0, b"gpt-6.2-sol", b"unknown"), (0, b"? shortcuts", b""),
                           (0, b"v5.0.0-alpha.10", b"v5.0.0-alpha.9"),
                           (1, b"\x1b[1A", b""), (1, b"read ", b"edit "),
                           (1, b"  \x1b[2m/read", b"  /read"), (2, b"fee.py\x1b[0m", b"fee.py"),
                           (1, b"Checks", b""), (1, bench.READY, historical.READY),
                           (2, b"live, rechecked", b"live"), (2, b" * ", b" + "),
                           (2, b"\x1b[3C", b"")]:
                with self.subTest(change=change, continuous=continuous), \
                        tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
                    self.capture(Path(folder), continuous, change)


if __name__ == "__main__":
    unittest.main()

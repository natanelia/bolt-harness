"""Check the startup protocol and reject incomplete or mismatched terminal evidence."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bench_welcome as bench


def counters(_):
    return dict(Pss=1100, Pss_File=1000, Pss_Anon=100, Pss_Shmem=0, SwapPss=0, Rss=1200,
                initial_pss=1100, approx_hwm_kib=1200, text=960, data=40, other=100, threads=1, fds=3)


class Welcome(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.path = self.base / "samples.jsonl"

    def simulate(self, change=None):
        # Exercise the real interval boundaries, fixture, transcript and
        # identity checks without a TTY, account, compiler or Linux process.
        @contextlib.contextmanager
        def terminal(exe, home, args):
            revision = bench.version(home / "project", [bench.FILE])
            release = "5.0.0-alpha.6" if exe.name.startswith("control") else "5.0.0-alpha.7"
            parts = list(bench.expected(revision, release))
            if change:
                change(home, parts)
            # Deliberate gaps between stages must stay out of the timings.
            with patch.object(bench, "read_prompt", side_effect=parts), \
                    patch.object(bench, "monotonic_ns", side_effect=[110, 500, 517, 700, 731]):
                yield None, None, 100

        host = dict(platform=["Linux", "test", "x86_64"], quota=None, cpu="test")
        with patch.object(bench, "host_info", return_value=host), \
                patch.object(bench, "terminal", terminal), patch.object(bench, "send"), \
                patch.object(bench, "snapshot", counters), patch.object(bench, "ambient", return_value={"time_ns": 1}):
            bench.measure({"control": Path(bench.__file__), "trial": Path(__file__)},
                          2, 2, self.base, self.path)

    def test_balanced_pairs_exclude_warmups(self):
        rows = list(bench.order(100, 8))
        self.assertEqual(len(rows), 606)
        for form in bench.FORMS:
            timed = [(i, arm, copy) for i, key, arm, copy in rows if key == form and i]
            self.assertEqual([arm for _, arm, _ in timed[::2]].count("trial"), 50)
            for first, last in zip(timed[::2], timed[1::2], strict=True):
                self.assertEqual((first[0], first[2]), (last[0], last[0] % 8))
                self.assertEqual(last[2], first[2])
                self.assertNotEqual(first[1], last[1])

    def test_complete_trial(self):
        self.simulate()
        self.assertNotIn(bench.BODY.splitlines()[0], self.path.read_bytes())
        self.assertNotIn(str(self.home).encode(), self.path.read_bytes())
        samples = bench.audit(self.path)
        self.assertEqual(set(samples), {(form, arm) for form in ("bh", "chat", "tui") for arm in bench.ARMS})
        for rows in samples.values():
            self.assertEqual([(row["cycle"], row["copy"]) for row in rows], [(1, 1), (2, 0)])
            for row in rows:
                self.assertEqual(tuple(row[k] for k in bench.TIMINGS), (10, 17, 31))

    def test_reject_different_behavior(self):
        for phase, before, after in ((0, b"1024 MiB", b"1025 MiB"), (1, b"read ", b"edit "),
                                     (2, b"live, rechecked", b"live"), (2, b" * ", b" + ")):
            def replace(home, parts):
                self.assertIn(before, parts[phase])
                parts[phase] = parts[phase].replace(before, after)

            with self.subTest(phase=phase, before=before), tempfile.TemporaryDirectory() as root:
                self.base = Path(root)
                self.path = self.base / "invalid.jsonl"
                with self.assertRaises(ValueError):
                    self.simulate(replace)

    def test_home_or_project_writes_invalidate_a_trial(self):
        def write_state(home, parts):
            (home / "state").mkdir()

        with self.assertRaisesRegex(ValueError, "Changed fixture or private state"):
            self.simulate(write_state)

    def test_reject_bad_samples_or_missing_footer(self):
        self.simulate()
        raw = self.path.read_bytes()

        def reject(rows):
            self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            with self.assertRaises(ValueError):
                bench.audit(self.path)

        rows = list(map(json.loads, raw.splitlines()))
        for broken in (rows[1:], rows[:-1], [*rows, {}], [*rows[:1], *rows[2:]],
                       [rows[0], rows[2], rows[1], *rows[3:]]):
            reject(broken)
        for index, fields in [(0, dict(cycles=True)), (0, dict(platform=[])), (0, dict(forms={})),
                              (1, dict(copy=1)), (2, dict(start_ns=True)), (3, dict(view_ns=0)),
                              (4, dict(release="wrong")), (5, dict(transcript="f"*64)),
                              (6, dict(prompt=dict(counters(None), Pss_Anon=1))),
                              (7, dict(preview=dict(counters(None), fds=0))),
                              (8, dict(prompt=dict(counters(None), threads=0))),
                              (9, dict(grant_ns=-1)), (10, dict(unexpected=True)),
                              (-1, dict(revision="d"*64)), (-1, dict(binaries={}))]:
            with self.subTest(index=index, fields=fields):
                changed = rows.copy()
                changed[index] = dict(rows[index], **fields)
                reject(changed)

    def test_record_bounds(self):
        for raw in (b"", b"{}", b"[]\n", b" " * bench.MAX_RECORD + b"{}\n"):
            with self.assertRaises(ValueError):
                bench.take(io.BytesIO(raw))
        with self.assertRaises(ValueError):
            bench.record(io.BytesIO(), dict(field="x"*bench.MAX_RECORD))


if __name__ == "__main__":
    unittest.main()

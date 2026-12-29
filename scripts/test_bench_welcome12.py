"""Exercise both welcome clocks and their reader without starting a process."""
import copy
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bench_welcome11 as previous
import bench_welcome12 as lab
from test_bench_welcome import counters


class Launch(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tiny.jsonl"
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Replay executed a program")))

    def rows(self, continuous):
        # Tiny synthetic timings exercise the complete capture encoding. They
        # must never qualify as a measured release or start either executable.
        d = lab._driver
        rev = "b" * 64
        schema = lab.CONTINUOUS if continuous else lab.SCHEMA
        data = [dict(schema=schema, seed=d.SEED, cycles=2, copies=2, forms=d.FORMS,
                     binaries=lab.BINARIES, script=lab.editor.DRIVER_SHA, revision=rev,
                     fixture=sha256(d.BODY).hexdigest(), units="ns, KiB", before={"time_ns": 100},
                     cpu="synthetic", platform=["Linux", "fixture", "x86_64"], quota="sample")]
        for cycle, form, arm, slot in d.order(2, 2):
            release = lab.RELEASES[arm]
            extra = dict(elapsed_ns=12) if continuous else dict(prompt=counters(None))
            data.append(dict(cycle=cycle, form=form, arm=arm, copy=slot, start_ns=7, grant_ns=3, view_ns=2,
                             preview=counters(None), release=release, **extra,
                             transcript=d.transcript(lab.expected(rev, release))))
        data.append(dict(after={"time_ns": 500}, revision=rev, binaries=lab.BINARIES))
        return data

    def encode(self, rows):
        output = io.BytesIO()
        with patch.object(lab.os, "sched_getaffinity", return_value={1}, create=True):
            for row in rows:
                lab.record(output, row)
        self.path.write_bytes(output.getvalue())

    def test_launch_forms_clock_scope_and_historical_isolation(self):
        for continuous in (False, True):
            self.encode(self.rows(continuous))
            groups = lab.audit(self.path, continuous)
            self.assertEqual(set(groups), {(form, arm) for form in lab.FORMS for arm in lab.RELEASES})
            self.assertTrue(all(len(rows) == 2 for rows in groups.values()))
            with self.assertRaisesRegex(ValueError, "launch profile"):
                lab.summary(self.path, continuous)
            with self.assertRaises(ValueError):
                previous.audit(self.path)
        self.assertIsNot(previous._driver, lab._driver)

    def test_driver_cpu_release_and_arm_must_match(self):
        data = self.rows(False)
        self.encode(data)
        head = json.loads(self.path.read_bytes().splitlines()[0])
        for key in ("script", "driver", "tools", "controllers", "editor", "binaries", "terminal", "cpus"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "protocol"):
                lab.check(dict(head, **{key: [0, 1] if key == "cpus" else ""}))
        with self.assertRaisesRegex(ValueError, "arm"):
            lab.check(dict(arm="trial", release=lab.control.VERSION))
        with self.assertRaisesRegex(ValueError, "binaries"):
            self.encode([dict(data[0], binaries=previous.BINARIES)])

    def test_full_frame_and_grant(self):
        for version in lab.RELEASES.values():
            rev = "a" * 64
            start, grant, body = lab.expected(rev, version)
            self.assertEqual(lab.check_start(start, rev), (version, (start, grant, body)))
            self.assertEqual((grant, body), previous.expected(rev, lab.control.VERSION)[1:])
            with self.assertRaises(ValueError):
                lab.check_start(start[:-1], rev)

    def test_seal_detects_changed_timing_and_footer(self):
        self.encode(self.rows(False))
        raw = self.path.read_bytes()
        for original, altered in [(b'"start_ns":7', b'"start_ns":8'), (b'"time_ns":500', b'"time_ns":550')]:
            self.assertIn(original, raw)
            self.path.write_bytes(raw.replace(original, altered, 1))
            with self.assertRaisesRegex(ValueError, "Damaged"):
                lab.audit(self.path)
        for corrupt in (raw[:-1], raw + b"\n", raw.replace(b'"seed":', b'"seed":0,"seed":', 1)):
            self.path.write_bytes(corrupt)
            with self.assertRaises(ValueError):
                lab.audit(self.path)

    def test_resealed_samples_still_check_inventory_time_and_transcript(self):
        rows = self.rows(True)
        for key, value in (("elapsed_ns", 11), ("cycle", 999), ("transcript", "f" * 64)):
            changed = copy.deepcopy(rows)
            changed[3][key] = value
            self.encode(changed)
            with self.assertRaises(ValueError):
                lab.audit(self.path)
        self.encode(rows[:-2] + rows[-1:])
        with self.assertRaises(ValueError):
            lab.audit(self.path)


if __name__ == "__main__":
    unittest.main()

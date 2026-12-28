"""Replay smoke and failure controls. Uses synthetic transcripts without apps, PTYs or /proc."""
import copy
from hashlib import sha256
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure as m


def transcript():
    trials = {"release": 3, "other": 4}
    mapping = m.arms(trials)
    labels = {k: dict(sha256=v, version="test", path_alias_warning=False)
              for k, v in {**m.REF, "release": m.BASE, "other": "c"*64}.items()}
    setup = dict(schema=m.SCHEMA, drivers=m.methods(), trials=trials, binaries=labels, revision="d"*64,
                 content=m.chat.fixture(m.KIB, m.COUNT), tree="a"*64, arch="x86_64", cpu="Test CPU",
                 quota="400000 100000", kernel="6", path_type="tmpfs", python="3.12.0",
                 cpus=[0, 1, 2, 3], ready_ns=dict.fromkeys([*mapping, "codex4"], 123),
                 rounds=3, seed=24345, before=m.environment())
    events = [setup]
    expected = m.outputs(mapping, setup["revision"])
    for trial, sequence in m.schedule(mapping, setup["seed"], setup["rounds"]):
        samples = {}
        for key in sequence:
            delay = (0, 2, 3, 6)[trial] if trial else 123
            if key == "other-parallel":
                delay *= 0.5
            row = dict(ns=int(delay*1e6), output=expected[key])
            if key in mapping:
                row.update(cpu_ns=2000000, reads=8391646, process=dict(
                    threads=3, fds=4, Rss=3904, Pss=3896, Pss_File=3756, Pss_Shmem=0,
                    Pss_Anon=140, SwapPss=0, approx_hwm_kib=4156))
            samples[key] = row
        events.append(dict(trial=trial, order=sequence, samples=samples))
    events.append(dict(tree=setup["tree"], after=m.environment(),
                       checks={k: m.parallel.CHECKS.copy() for k in trials}))
    return events


def seal(events):
    lines = b"".join(map(m.wire, events))
    return lines + m.wire({"sha256": sha256(lines).hexdigest()})


class Dispatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(m, "environment", return_value={}):
            cls.data = transcript()

    def setUp(self):
        fix = patch.object(m.chat, "fixture", return_value=self.data[0]["content"])
        fix.start()
        self.addCleanup(fix.stop)

    def test_warmup_excluded_and_paired(self):
        header, rows = m.replay(io.BytesIO(seal(self.data)))
        self.assertEqual(header["rounds"], 3)
        report = m.report(rows)
        self.assertEqual(report["release-single"]["wall_ms"], [3, 6])
        self.assertEqual(report["other-parallel"]["release-parallel"], [3, 0.5])
        self.assertEqual(report["release-parallel"]["codex4"], [0, 1])
        self.assertEqual(report["other-parallel"]["cpu_ms"], [2, 2])
        self.assertNotIn("cpu_ms", report["codex4"])

    def test_ineligible_treatment(self):
        for name, n in (("0", 3), ("../out", 4), ("bad", True), ("ok", 2), ("codex", 3), ("rg", 3)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                m.arms({"release": 3, name: n})

    def test_inputs_and_schedule(self):
        for path, value in (
            ((0, "binaries", "codex", "sha256"), "f"*64),
            ((0, "drivers", "measure.py"), "0"*64),
            ((0, "cpus"), [0, 1, 2, 2]),
            ((0, "rounds"), 4),
            ((0, "trials", "other"), 3),
            ((1, "order"), []),
            ((2, "trial"), True),
            ((3, "samples", "rg4", "output"), "e"*64),
            ((4, "samples", "other-parallel", "output"), self.data[1]["samples"]["release-parallel"]["output"]),
            ((-1, "checks", "other", "fifo"), 0),
            ((-1, "tree"), "b"*64),
        ):
            event = copy.deepcopy(self.data)
            target = event
            for item in path[:-1]:
                target = target[item]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                m.replay(io.BytesIO(seal(event)))

    def test_counters(self):
        for key, invalid in (("reads", 4194304), ("cpu_ns", 0), ("ns", True),
                             ("Pss", -1), ("SwapPss", 1), ("threads", 0)):
            rows = copy.deepcopy(self.data)
            sample = rows[2]["samples"]["release-parallel"]
            (sample if key in sample else sample["process"])[key] = invalid
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.replay(io.BytesIO(seal(rows)))

    def test_torn_duplicate_and_resealed_gaps(self):
        raw = seal(self.data)
        for bad in (raw[:-1], raw + b"\n", raw.replace(b'{', b'{"foo":1,"foo":1,', 1),
                    raw.replace(b'123', b'124', 1), seal(self.data[:-1]), seal(self.data + [self.data[-1]]),
                    b" "*65537 + raw):
            with self.assertRaises(ValueError):
                m.replay(io.BytesIO(bad))


if __name__ == "__main__":
    unittest.main()

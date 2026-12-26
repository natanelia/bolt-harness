#!/usr/bin/env python3
"""Use only the public streams of a completed two-pair lane pilot. No Bolt or VM."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import series as s
import report as r


def save(path, rows):
    data = b"".join(json.dumps(row, sort_keys=True, separators=(",",":")).encode()+b"\n" for row in rows)
    path.write_bytes(data)
    return sha256(data).hexdigest()


def copy_public(pilot, destination, variant=""):
    """Tiny private fixture. Never copy state. Invented IDs and counters never leave the test."""
    header, *rows = r.records(pilot/"results.jsonl")
    if header["pairs"] != 2:
        raise ValueError("Use the initial two-pair pilot")
    destination.mkdir()
    if variant == "host":
        header["kernel"] += "-other"
    if variant == "driver":
        header["script_sha256"] = "1"*64
    keep = ""
    if variant == "effect":
        recovery = r.records(pilot/"0-per_check/recover.jsonl")
        keep = next(e["effect"] for e in recovery[-1]["result"]["events"] if e["kind"]=="intent")
    if variant == "task":
        keep = rows[0]["task"]

    def change(match):
        key = match[1]
        return key if key == keep else sha256(("synthetic-"+key).encode()).hexdigest()[:32]

    for row in rows[:-1]:
        arm = f"{row['cycle']}-{row['arm']}"
        folder = destination/arm
        folder.mkdir()
        for name in ("run","explain","recover"):
            raw = (pilot/arm/(name+".jsonl")).read_bytes()
            if sha256(raw).hexdigest() != row["streams"][name]:
                raise ValueError("changed pilot")
            # The primer block is a plain Git-style public copy including empty stderr files.
            (folder/(name+".stderr")).touch()
            if not variant:
                (folder/(name+".jsonl")).write_bytes(raw)
                continue
            modified = re.sub(r'(?<=")([0-9a-f]{32})(?=")', change, raw.decode())
            events = list(map(json.loads,modified.splitlines()))
            if name != "recover":
                events[-1]["receipt"]["started_ms"] += 600_000
            row["streams"][name] = save(folder/(name+".jsonl"), events)
            if name == "run":
                row["task"] = events[0]["task"]
        if variant:
            for reading in (row["start"],row["finish"]):
                reading["time_ns"] += 600_000_000_000
                if variant != "counter":
                    reading["cpu"] = re.sub(r"(?m)^(usage_usec|throttled_usec) (\d+)$",
                        lambda m:m[1]+" "+str(int(m[2])+10_000_000_000), reading["cpu"])
            if variant == "clock":
                row["start"]["time_ns"] = 1
    save(destination/"results.jsonl", [header,*rows])


class Combine(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(directory.cleanup)
        self.first = Path(directory.name)/"first"
        self.second = Path(directory.name)/"second"
        copy_public(PILOT,self.first)

    def collect(self,variant):
        copy_public(PILOT,self.second,variant)
        # Test small examples only. The public reader always requires five blocks of twenty.
        with patch.object(s,"BLOCKS",2), patch.object(s,"PAIRS",2):
            return s.series([self.first,self.second])

    def test_no_private_state(self):
        self.assertFalse(any(self.first.glob("*/state")))
        self.assertEqual(len(list(self.first.glob("*/*.stderr"))),12)
        self.assertEqual(r.report(PILOT),r.report(self.first))
        combined = self.collect("new")
        self.assertEqual(combined["guest_starts"],24)
        self.assertEqual(combined["tasks"],8)
        self.assertEqual(combined["totals"]["per_task"]["repeated_create_us"],0)
        self.assertGreater(combined["totals"]["per_check"]["repeated_create_us"],0)
        self.assertEqual(combined["aggregate"]["metrics"]["wall_us"]["task_over_check"]["p50"],
                         r.report(self.first)["paired"]["primary_us"]["p50"])
        self.assertEqual([g["pairs"] for g in combined["first_arm"].values()],[2,2])
        self.assertFalse(combined["default_change"])

    def test_shape_is_fixed(self):
        self.assertEqual((s.BLOCKS,s.PAIRS),(5,20))
        with self.assertRaises(r.Invalid):
            s.series([self.first]*5)
        with self.assertRaises(r.Invalid):
            s.series([self.first])

    def test_replay(self):
        with self.assertRaisesRegex(r.Invalid,"replayed block"):
            self.collect("")

    def test_duplicated_task(self):
        with self.assertRaisesRegex(r.Invalid,"repeated task or effect"):
            self.collect("task")

    def test_duplicated_effect(self):
        with self.assertRaisesRegex(r.Invalid,"repeated task or effect"):
            self.collect("effect")

    def test_host(self):
        with self.assertRaisesRegex(r.Invalid,"host profile"):
            self.collect("host")

    def test_clock(self):
        with self.assertRaisesRegex(r.Invalid,"overlap"):
            self.collect("clock")

    def test_counter(self):
        with self.assertRaisesRegex(r.Invalid,"host counters"):
            self.collect("counter")

    def test_input(self):
        with self.assertRaisesRegex(r.Invalid,"unexpected lane block"):
            self.collect("driver")

    def test_bad_stream(self):
        (self.first/"0-per_task/run.stderr").write_bytes(b"unexpected")
        with self.assertRaisesRegex(r.Invalid,"single-block replay"):
            self.collect("new")


if __name__ == "__main__":
    PILOT = Path(sys.argv.pop(1))
    unittest.main()

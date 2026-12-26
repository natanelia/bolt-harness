"""The probe benchmark requires the same usable profile and no account lookups."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bench_engine_probe import IMAGE, SCHEMA, SEED, audit, order, result


def profile(live):
    return dict(guest="local profile matched" if live else "not probed",
                login="implicit account lookup excluded", entitlement="unknown",
                inference=False, host_apply=False, codex_required=False, host="linux-x86_64",
                guest_profile="linux-amd64/qemu-checkpoint/1", image=IMAGE)


class Probe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"pair.jsonl"
        self.head = dict(schema=SCHEMA, seed=SEED, cycles=2, driver="a"*64, launcher="b"*64,
                         binaries=dict(control={"sha256": "c"*64}, trial={"sha256": "d"*64}), before={})
        self.rows = [dict(cycle=i, live=live, arm=name, result=profile(live), wall_ns=1+i, cpu_us=i,
                          maxrss_kib=200, minor_faults=20, voluntary_switches=1, forced_switches=0)
                     for i, live, name in order(2)]

    def read(self):
        records = [self.head, *self.rows, dict(after={})]
        self.path.write_text("".join(json.dumps(row)+"\n" for row in records))
        with patch("builtins.print"):
            return audit(self.path)

    def test_only_one_readiness_event(self):
        event = dict(schema="bolt.event/1", seq=1, event="terminal", exit=0, status="answered",
                     result=profile(True))
        raw = json.dumps(event)
        self.assertEqual(result(raw, 0, True), profile(True))
        for wire in [raw+"\n"+raw, "", json.dumps(dict(event, seq=2)),
                     json.dumps(dict(event, task="active")), json.dumps(dict(event, event="progress"))]:
            with self.assertRaises(ValueError):
                result(wire, 0, True)
        with self.assertRaises(ValueError):
            result(raw, 1, True)

    def test_both_modes_paired_without_the_warmup(self):
        samples = self.read()
        self.assertEqual(len(samples), 4)
        for values in samples.values():
            self.assertEqual([v["cycle"] for v in values], [1, 2])

    def test_unavailable_or_exposed_cannot_claim_faster(self):
        row = next(r for r in self.rows if r["live"] and r["arm"] == "trial")
        for extra in [dict(login="signed in"), dict(image="unknown"), dict(inference=True),
                      dict(guest="profile unavailable"), dict(guest="not probed"),
                      dict(host="other"), dict(entitlement="active"), dict(codex_required=True)]:
            row["result"] = dict(profile(True), **extra)
            with self.assertRaises(ValueError):
                self.read()

    def test_invalid_samples(self):
        for updates in [dict(maxrss_kib=None), dict(cpu_us=-1), dict(wall_ns=0), dict(wall_ns=True),
                        dict(error="command"), dict(cycle=2), dict(arm="unknown")]:
            with patch.dict(self.rows[0], updates), self.assertRaises(ValueError):
                self.read()
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.read()

    def test_duplicate_binaries(self):
        self.head["binaries"]["trial"] = dict(self.head["binaries"]["control"])
        with self.assertRaises(ValueError):
            self.read()


if __name__ == "__main__":
    unittest.main()

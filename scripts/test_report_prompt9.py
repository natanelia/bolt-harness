"""Synthetic paired PTY and citation replays. No executable, guest or account."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import report_prompt9 as report
from test_bench_welcome import counters


class PromptComparison(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.pins = {
            "control": dict(version="5.0.0-alpha.8", sha256="1"*64, checker="3"*64),
            "trial": dict(version="5.0.0-alpha.9", sha256="2"*64, checker="4"*64),
        }
        self.builds = {arm: item["sha256"] for arm, item in self.pins.items()}
        for key, n in (("TRIALS", 3), ("COPIES", 2)):
            p = patch.object(report, key, n)
            p.start()
            self.addCleanup(p.stop)
        for name, driver, schema in report.KINDS:
            self.fixture(name, driver, schema)

    def fixture(self, name, driver, schema):
        revision = str(schema[-1]) * 64
        initial = {"time_ns": 500, "memory_limit": "12345"}
        h = dict(schema=schema, seed=driver.SEED, binaries=self.builds, cycles=3, copies=2,
                 script=(report.historical_recorder(driver) if driver is report.welcome else report.sha(Path(driver.__file__))),
                 fixture=driver.hashlib.sha256(driver.BODY).hexdigest(),
                 platform=["Linux", "test", "x86_64"], before=initial)
        end = dict(after=initial)
        samples = [h]
        if driver == report.welcome:
            h.update(forms=driver.FORMS, revision=revision, cpu="fixture", quota=None, units="ns, KiB")
            end.update(binaries=self.builds, revision=revision)
            for cycle, form, arm, copy in driver.order(3, 2):
                start = ((2000, 1, 50, 99) if arm == "control" else (200, 60, 99, 10))[cycle]
                release = self.pins[arm]["version"]
                row = dict(cycle=cycle, form=form, arm=arm, copy=copy, release=release,
                           start_ns=start, grant_ns=100, view_ns=140, preview=counters(None),
                           transcript=driver.transcript(driver.expected(revision, release)))
                if schema == driver.CONTINUOUS:
                    row["elapsed_ns"] = start+240
                else:
                    row["prompt"] = counters(None)
                samples.append(row)
        else:
            h.update(units="KiB")
            for i, (cycle, arm, copy) in enumerate(driver.placements(3, 2)):
                ref = dict(path=driver.HIT, line=driver.LINE, content=driver.digest("bolt.span/1", driver.LINE_BYTES),
                           revision=revision, **{"from": 6105, "to": 6105+len(driver.LINE_BYTES)})
                samples.append(dict(cycle=cycle, arm=arm, copy=copy, task=f"{i:032x}", base=revision,
                                    checker=self.pins[arm]["checker"], matches=1, ref=ref, decisions=2,
                                    start_ns=10, pss_kib=1234, **{stage: counters(None) for stage in driver.STAGES}))
        self.save(name, [*samples, end])

    def save(self, name, rows):
        (self.folder / name).write_text("".join(json.dumps(row)+"\n" for row in rows))

    def test_pairing_and_scopes(self):
        saved = report.replay(self.folder, self.pins)
        row = saved["editor"]["bh"]
        self.assertEqual(row["prompt_ns"]["trial"], dict(n=3, p50=60, p95=99))
        self.assertEqual(row["prompt_ns"]["paired_delta"], dict(n=3, p50=49, p95=59))
        self.assertEqual(row["preview_ns"]["trial"]["p50"], 300)
        self.assertEqual(row["prompt"]["Pss_Anon"]["control"]["p50"], 100)
        self.assertEqual(saved["layout"]["cited"]["Rss"]["trial"]["p50"], 1200)
        self.assertIn("Plain preview", report.markdown(saved))
        self.assertIn("Anonymous alpha.9", report.markdown(saved))

    def test_different_release(self):
        for key in ("version", "checker", "sha256"):
            pins = deepcopy(self.pins)
            pins["trial"][key] = pins["control"][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.replay(self.folder, pins)

    def test_changed_observations(self):
        for name, field, value, index in (("start.jsonl", "quota", "different", 0),
                                           ("preview.jsonl", "elapsed_ns", 1, 1),
                                           ("start.jsonl", "script", "1"*64, 0),
                                           ("layout.jsonl", "copies", 1, 0),
                                           ("start.jsonl", "transcript", "0"*64, 2),
                                           ("layout.jsonl", "platform", ["Linux", "other", "x86_64"], 0),
                                           ("layout.jsonl", "decisions", 3, 4)):
            path = self.folder / name
            raw = path.read_bytes()
            entries = [json.loads(x) for x in raw.splitlines()]
            entries[index][field] = value
            self.save(name, entries)
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.replay(self.folder, self.pins)
            path.write_bytes(raw)


if __name__ == "__main__":
    unittest.main()

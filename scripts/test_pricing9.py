"""Exercise the new release adapter offline. No Bolt, guest, profile or network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import check_pricing8 as prior
import check_pricing9 as check
from test_pricing8 import events


class Regrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The older, pinned pair is a grader parity fixture only. The release
        # entry point has no repair override and must reject those captures.
        cls.proof = check.reference(prior.REPAIR, prior.BINARY)

    def test_same_oracle_with_separate_provenance(self):
        summary, trials, patch = self.proof
        old, expected, exported = prior.reference(prior.REPAIR)
        self.assertTrue(check.same(trials, expected))
        self.assertEqual(patch, exported)
        self.assertNotEqual(summary["script"], old["script"])
        self.assertEqual(summary["validator"], old["script"])
        with self.assertRaises(ValueError):
            check.reference(prior.REPAIR, "0"*64)
        with self.assertRaises(ValueError):
            check.replay(prior.LAB / "pricing", self.proof)

    def test_replay_requires_each_bound_trial(self):
        summary, trials, patch = self.proof
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            export = folder / "checkout.patch"
            export.write_bytes(patch)
            runs = {}
            for i, (name, trial) in enumerate(trials.items()):
                task = f"{i:032x}"
                trace = folder / (name + ".jsonl")
                rows = events(trial, task)
                raw = [json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) for r in rows]
                trace.write_bytes(("\n".join(raw) + "\n").encode())
                runs[name] = dict(task=task, exit=rows[-1]["exit"], sha256=check.sha(trace))
            report = folder / "report.json"
            record = dict(summary, runs=runs)
            report.write_text(json.dumps(record))
            result = check.replay(folder, self.proof)
            self.assertEqual([r["after"]["passed"] for r in result.values()], [4, 16, 18])
            for key in ("binary", "checker", "repair_sha256", "recheck", "validator", "grader"):
                with self.subTest(field=key), self.assertRaises(ValueError):
                    report.write_text(json.dumps(dict(record, **{key: "changed"})))
                    check.replay(folder, self.proof)
            report.write_text(json.dumps(record))
            export.write_bytes(check.ALTERNATE.read_bytes())
            with self.assertRaises(ValueError):
                check.replay(folder, self.proof)
            export.write_bytes(patch)
            trace.write_bytes(("\n".join(raw[:-1]) + "\n").encode())
            runs[name]["sha256"] = check.sha(trace)
            report.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                check.replay(folder, self.proof)


if __name__ == "__main__":
    unittest.main()

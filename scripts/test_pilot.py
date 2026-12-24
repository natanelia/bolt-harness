"""Adversarial controls for the offline experiment tools."""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import itertools
import os
from pathlib import Path
import tempfile
import unittest

from pilot import plan, records
from pilot.__main__ import main
from pilot.example import example


def stage(phase):
    design = example()
    design["phase"] = phase
    design["experiment"] = phase
    for t in design["tasks"]:
        for key in ("id", "family", "lineage"):
            t[key] = phase + "-" + t[key]
    return design


class Registration(unittest.TestCase):
    def test_every_arm_order_is_balanced_with_fresh_scopes(self):
        design = example()
        design["repetitions"] = 2
        registration = plan.register(design)
        self.assertEqual(plan.check(registration), design)
        self.assertNotEqual(plan.register(design)["identity"], registration["identity"])
        assignments = registration["samples"]
        self.assertEqual(len(assignments), 432)
        for key in ("id", "cache_scope"):
            self.assertEqual(len(set(r[key] for r in assignments)), 432)
        expected = Counter({order: 4 for order in itertools.permutations(plan.ARMS)})
        for repeat, cache in itertools.product([1, 2], plan.CACHES):
            subset = [r for r in assignments if (r["repeat"], r["cache"]) == (repeat, cache)]
            blocks = [subset[i:i + 3] for i in range(0, len(subset), 3)]
            self.assertTrue(all(len({r["task"] for r in group}) == 1 for group in blocks))
            self.assertEqual(Counter(tuple(r["arm"] for r in group) for group in blocks), expected)

    def test_mixed_eligibility_and_missing_controls_are_rejected(self):
        for field, bad in [("deadline_ms", 0), ("peak_kib", 0), ("spend_microusd", True),
                           ("consent", "yes"), ("kind", "feature"), ("language", "typescript"),
                           ("id", "example-01"), ("lineage", "example-01"), ("family", "a/b"),
                           ("tags", ["unexpected"])]:
            design = example()
            design["tasks"][0][field] = bad
            with self.assertRaises(records.Invalid, msg=field):
                plan.register(design)
        for alter in [
            lambda d: d.pop("change"), lambda d: d["arms"].pop("codex"),
            lambda d: d["control"].pop("prices"),
            lambda d: d.update(goal="quality"), lambda d: d.update(repetitions=101),
            lambda d: d["tasks"].pop(),
            lambda d: d.update(tasks=[dict(t, family="one") for t in d["tasks"]]),
            lambda d: d.update(tasks=[dict(t, tags=[]) for t in d["tasks"]]),
            lambda d: d["arms"].update(bolt=d["arms"]["bolt_minimal"]),
        ]:
            design = example()
            alter(design)
            with self.assertRaises(records.Invalid):
                plan.register(design)

    def test_confirmation_requires_fresh_repositories_and_lineages(self):
        dev = plan.register(stage("development"))
        confirm = stage("confirmation")
        with self.assertRaises(records.Invalid):
            plan.register(confirm)
        good = plan.register(confirm, [dev])
        self.assertEqual(plan.check(good), confirm)
        for field in ("family", "lineage"):
            bad = deepcopy(confirm)
            bad["tasks"][0][field] = dev["plan"]["tasks"][0][field]
            with self.assertRaises(records.Invalid):
                plan.register(bad, [dev])

    def test_registration_changes_and_assignment_drift_are_detected(self):
        original = plan.register(example())
        changed = deepcopy(original)
        changed["plan"]["tasks"][0]["spend_microusd"] += 1
        with self.assertRaises(records.Invalid):
            plan.check(changed)
        changed = deepcopy(original)
        changed["samples"].reverse()
        changed["identity"] = records.digest({k:v for k,v in changed.items() if k != "identity"})
        with self.assertRaises(records.Invalid):
            plan.check(changed)

    def test_private_cli_roundtrip_and_malformed_files(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            design, key = Path(tmp) / "plan.json", Path(tmp) / "private.json"
            main(["example", "--out", str(design)])
            main(["register", str(design), "--out", str(key)])
            main(["check", str(key)])
            self.assertEqual(plan.check(records.load(key)), example())
            if os.name == "posix":
                self.assertEqual(key.stat().st_mode & 0o077, 0)
                alias = key.with_name("alias")
                alias.symlink_to(key)
                with self.assertRaises(records.Invalid):
                    records.load(alias)
            with self.assertRaises(FileExistsError):
                records.save(key, {})
            for data in [b'{"k":1,"k":2}', b'{"k":NaN}', b'{"incomplete":', b'\xff']:
                design.write_bytes(data)
                with self.assertRaises(records.Invalid):
                    records.load(design)
            design.write_bytes(b'{"k":1}')
            with self.assertRaises(records.Invalid):
                records.load(design, lines=True)


if __name__ == "__main__":
    unittest.main()

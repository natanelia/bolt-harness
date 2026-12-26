"""Negative controls for the stored journal and history experiments."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from check_replay_bench import HISTORY_CONTROLS, history, identity, recovery

ROOT = Path(__file__).resolve().parents[1]/"evidence/development/replay"


class ReplayEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds = {k: identity(ROOT/(r+".jsonl"))["sha256"]
                      for k, r in (("control", "7a89d47"), ("candidate", "0f7f646"))}
        cls.replay = json.loads((ROOT/"share-journal.json").read_text())
        cls.pages = json.loads((ROOT/"share-history.json").read_text())

    def test_existing_complete_trials(self):
        recovery(self.replay, self.builds, 100)
        history(self.pages, self.builds, 100)

    def test_pair_and_build_identity(self):
        for check, original in ((recovery, self.replay), (history, self.pages)):
            for change in ("lost", "repeated", "reordered", "negative", "different build"):
                with self.subTest(check=check.__name__, change=change):
                    d = deepcopy(original)
                    builds = dict(self.builds)
                    rows = d["samples"]
                    if change == "lost":
                        rows.pop()
                    elif change == "repeated":
                        rows[6] = rows[4]
                    elif change == "reordered":
                        rows[:2] = reversed(rows[:2])
                    elif change == "negative":
                        rows[3]["wall_ns"] = -1
                    else:
                        builds["control"] = "e"*64
                    with self.assertRaises(ValueError):
                        check(d, builds, 100)

    def test_replay_side_effects_and_recomputed_statistics(self):
        for key in HISTORY_CONTROLS:
            with self.subTest(field=key), self.assertRaises(ValueError):
                history(dict(self.pages, **{key: False}), self.builds, 100)
        for case in ("read", "eight_edits"):
            damaged = deepcopy(self.replay)
            damaged["fixtures"][case]["negative_controls"] -= 1
            with self.subTest(case=case), self.assertRaises(ValueError):
                recovery(damaged, self.builds, 100)
        damaged = deepcopy(self.replay)
        damaged["summary"]["read"]["candidate"]["wall_ns"]["p95"] -= 1
        with self.assertRaises(ValueError):
            recovery(damaged, self.builds, 100)
        damaged = deepcopy(self.pages)
        damaged["distribution_ns"]["control"]["p50"] += 1
        with self.assertRaises(ValueError):
            history(damaged, self.builds, 100)

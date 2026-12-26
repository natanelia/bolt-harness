import json
import unittest
from unittest.mock import patch

import audit_formal8 as suite


class FormalArchive(unittest.TestCase):
    def test_release_and_experiment_are_separate(self):
        result = suite.audit()
        self.assertEqual(result["baseline"], dict(models=45, states=14337, mutations=523, witnesses=306,
                                                  replay_files=20, replay_states=234))
        self.assertEqual(set(result["additional"]), {"SessionPage", "ProfilePreflight"})
        self.assertEqual(result["combined"], dict(models=47, states=15114, mutations=575, witnesses=324))
        self.assertEqual(result["research"]["FrozenSelection"],
                         dict(generated=459, states=241, depth=7, mutations=19, witnesses=5))

    def test_pair_disagreement_and_stale_source(self):
        for model, (directory, *_) in suite.CASES.items():
            prefix = f"experiments/{directory}/model/"
            files = suite.snapshot()
            for name in ("report.json", "report-tlc.json", model + ".tla", model + ".cfg"):
                key = prefix + name
                data = files[key]
                if name.endswith(".json"):
                    row = json.loads(data)
                    row["depth"] += 1
                    changed = json.dumps(row).encode()
                else:
                    changed = data + b"\n"
                with self.subTest(path=key), self.assertRaises(ValueError):
                    suite.pair(model, {**files, key: changed})

    def test_consistent_but_incomplete_pair(self):
        for group in ("mutations", "witnesses"):
            data = suite.snapshot()
            for name in suite.ENGINES:
                key = "experiments/sessions/model/" + name
                row = json.loads(data[key])
                row[group].popitem()
                data[key] = json.dumps(row).encode()
            with self.subTest(group=group), self.assertRaises(ValueError):
                suite.pair("SessionPage", data)

    def test_bound_inputs_are_checked_before_starting_the_historical_audit(self):
        files = suite.snapshot()
        for key in files:
            changed = {**files, key: files[key] + b" "}
            with self.subTest(path=key), patch.object(suite, "snapshot", return_value=changed), \
                    patch.object(suite.subprocess, "run") as proc:
                with self.assertRaisesRegex(ValueError, "Changed drivers"):
                    suite.audit()
                proc.assert_not_called()


if __name__ == "__main__":
    unittest.main()

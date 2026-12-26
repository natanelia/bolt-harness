"""Ensure agreement between engines cannot hide missing checks in both reports."""
import json
import unittest

import audit


class Report(unittest.TestCase):
    def test_complete(self):
        stats = audit.audit(json.loads(audit.DEFAULT.read_bytes(), object_pairs_hook=audit.unique))
        self.assertEqual(stats, dict(models=45, states=14337, mutations=523,
                                     witnesses=306, replay_files=20, replay_states=234))

    def test_disagreement(self):
        data = json.loads(audit.DEFAULT.read_bytes())
        data["tlc"]["models"]["AddonAuthority"]["states"] = 0
        with self.assertRaises(ValueError):
            audit.audit(data)
        with self.assertRaises(ValueError):
            json.loads('{"models":1,"models":1}', object_pairs_hook=audit.unique)

    def test_common_errors(self):
        for damage in (
                lambda r: r["models"].pop("ReviewGate"),
                lambda r: r["models"]["Citation"].update(model="0"*64),
                lambda r: r["models"]["RetryOrder"]["witnesses"].clear(),
                lambda r: r["models"]["AddonAuthority"]["counterexamples"]["forget_loss"].update(
                    violated="Fresh"),
                lambda r: r["replay"].update(projection="0"*64)):
            with self.subTest(change=damage), self.assertRaises(ValueError):
                data = json.loads(audit.DEFAULT.read_bytes())
                for entry in data.values():
                    damage(entry)
                audit.audit(data)


if __name__ == "__main__":
    unittest.main()

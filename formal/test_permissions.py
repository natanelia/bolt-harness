"""The archived permission report must fail closed even on symmetric corruption."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_permissions as protocol


def read_report():
    return json.loads(protocol.REPORT.read_bytes(), object_pairs_hook=protocol.unique)


class Permissions(unittest.TestCase):
    def test_frozen_evidence(self):
        summary = protocol.audit(read_report())
        self.assertEqual(summary, dict(generated=3768, states=1138, depth=10,
                                       mutations=44, witnesses=24, engines=["tla-ts", "tlc"]))

    def test_every_invariant_has_a_negative_control(self):
        source, config, cases = protocol.inputs()
        spec, properties = config.split("PROPERTY")
        self.assertEqual(properties.split(), ["Terminates"])
        rules = spec.split("INVARIANTS")[1].split()
        self.assertEqual(len(rules), 21)
        self.assertEqual(len(set(rules)), len(rules))
        self.assertEqual(set(rules), {invariant for kind, _, _, invariant, _ in cases if kind == "mutations"})
        self.assertEqual(len({text for _, _, text, _, _ in cases}), 68)
        self.assertTrue(all(1 < steps <= protocol.GRAPH[2] for _, _, _, _, steps in cases))
        for changed in (source.replace("advance == save", "advance == FALSE"),
                        "\\* advance == save\n" + source, source.rstrip()):
            with self.assertRaises(ValueError):
                list(protocol.variants(changed, config))
        with self.assertRaises(ValueError):
            list(protocol.variants(source, config.replace("Advisory", "")))

    def test_agreement_cannot_hide_shared_errors(self):
        for damage in (
            lambda row: row.update(states=1138.0),
            lambda row: row.update(states=1),
            lambda row: row["mutations"].pop("stale_spawn"),
            lambda row: row["mutations"]["invent_hit"].update(steps=True),
            lambda row: row["mutations"]["regrant"].update(violated="SessionOnly"),
            lambda row: row["witnesses"]["LiveSucceeded"].update(steps=8),
            lambda row: row["witnesses"].clear(),
        ):
            data = read_report()
            for engine in data["engines"].values():
                damage(engine)
            with self.assertRaises(ValueError):
                protocol.audit(data)

    def test_both_engines_and_matching_sources_are_required(self):
        for damage in (
            lambda data: data["engines"].pop("tlc"),
            lambda data: data["engines"]["tla-ts"].update(version="new"),
            lambda data: data["files"].update({"ChatPermissions.tla": "0" * 64}),
            lambda data: data["files"].pop("check_permissions.py"),
        ):
            data = read_report()
            damage(data)
            with self.assertRaises(ValueError):
                protocol.audit(data)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"states":1,"states":1138}', object_pairs_hook=protocol.unique)


if __name__ == "__main__":
    unittest.main()

"""Offline integrity and coverage checks for Sandboxed follow-ups."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_sandbox_draft as model


def report():
    return model.read(model.REPORT)


class SandboxDraft(unittest.TestCase):
    def test_depth_and_coverage(self):
        data = report()
        self.assertEqual(model.audit(data), dict(generated=401, states=238, depth=18,
                                                 mutations=67, witnesses=18, engines=["tla-ts", "tlc"]))
        for row in data["engines"].values():
            for name in ("ReadKeeps", "FailureKeeps"):
                self.assertEqual(row["witnesses"][name]["steps"], row["depth"])
            self.assertEqual(row["mutations"]["previous_helper"]["steps"], 17)
            self.assertEqual(row["mutations"]["lost_first_file"]["violated"], "History")
            self.assertEqual(row["mutations"]["review_first"]["steps"], 18)

    def test_each_rule_has_a_negative_control(self):
        _, config, cases = model.inputs()
        definitions, properties = config.split("PROPERTY")
        self.assertEqual(properties.split(), ["Terminates"])
        rules = definitions.split("INVARIANTS")[1].split()
        self.assertEqual(len(rules), 16)
        self.assertEqual(set(rules), {r for key, _, r, _ in cases.values() if key == "mutations"})
        self.assertTrue(all(1 < depth <= model.GRAPH[2] for _, _, _, depth in cases.values()))
        notes = (model.HERE / "SandboxDraft.md").read_text(encoding="utf-8")
        table = notes.split("## Rules", 1)[1].split("## Bounds", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_agreement_alone_is_insufficient(self):
        for change in (
            lambda row: row.update(depth=17),
            lambda row: row.update(states=238.0),
            lambda row: row["mutations"].pop("skip_second"),
            lambda row: row["mutations"]["task_alone"].update(steps=True),
            lambda row: row["mutations"]["unopened_helper"].update(violated="Review"),
            lambda row: row["witnesses"].pop("BackToDisk"),
            lambda row: row["witnesses"]["FailureKeeps"].update(steps=17),
        ):
            data = report()
            for row in data["engines"].values():
                change(row)
            with self.assertRaises(ValueError):
                model.audit(data)

    def test_pins_and_complete_sources(self):
        for change in (
            lambda data: data["engines"].pop("tlc"),
            lambda data: data["engines"]["tla-ts"].update(version="other"),
            lambda data: data["files"].update({"SandboxDraft.tla": "0"*64}),
            lambda data: data["files"].pop("check_sandbox_draft.py"),
            lambda data: data["files"].pop("check_sandboxed_chat.py"),
            lambda data: data["files"].pop("package-lock.json"),
        ):
            data = report()
            change(data)
            with self.assertRaises(ValueError):
                model.audit(data)


if __name__ == "__main__":
    unittest.main()

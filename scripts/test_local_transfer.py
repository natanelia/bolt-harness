"""Negative controls for ordinary PTY transfer trials. All replay is offline."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_transfer as lab

ARCHIVE = lab.HERE.parents[1]/"evidence/development/local-transfer"


class Transfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch")):
            cls.rows = lab.audit(ARCHIVE/"scripted.jsonl", "scripted")

    def test_ordinary_permissions_and_no_false_verification(self):
        self.assertEqual(len(self.rows), 8)
        for row in self.rows:
            repair = row["task"] == "fix"
            self.assertTrue(row["grade"]["delivered"])
            self.assertEqual(row["status"], "partial" if repair else "answered")
            self.assertEqual(row["host_changes"], repair)
            self.assertTrue(all(f["editable"] == repair for f in row["scope"]))
            self.assertEqual(row["usage"]["checks"], 0)
            self.assertEqual(row["usage"]["guest_attempts"], 0)

    def test_wrong_answer_even_with_valid_citation(self):
        row = self.rows[0]
        self.assertEqual(row["case"], "witness")
        for wrong in (b"'Quartz'", b"Quartz\n", b"Silver", b"Ruby"):
            wrong_row = dict(row, answer=lab.sha(wrong))
            self.assertTrue(lab.grade(wrong_row)["cited"])
            self.assertFalse(lab.grade(wrong_row)["delivered"])
        for field, wrong in (("path", "archive.py"), ("line", 1), ("revision", "a"*64), ("from", 22), ("to", 25)):
            altered = deepcopy(row)
            altered["refs"][0][field] = wrong
            self.assertFalse(lab.grade(altered)["delivered"])

    def test_adjacent_assignments_survive(self):
        row = next(r for r in self.rows if r["case"] == "python" and r["task"] == "fix")
        case = lab.CASES["python"]
        wrong = {path: text.replace(case["old"], case["new"]) for path, text in case["files"].items()}
        self.assertFalse(lab.grade(dict(row, project=lab.revision(wrong, True)))["delivered"])
        for field, value in (("status", "verified"), ("host_changes", False), ("saved", False), ("backups", []),
                             ("patch", lab.sha(b"")), ("candidate", row["base"]), ("unresolved", 1)):
            self.assertFalse(lab.grade(dict(row, **{field: value}))["delivered"])

    def test_search_hint_independent_of_target_and_only_before_dispatch(self):
        state = dict(mode="chat", recent=[], base="r0", continued=False, omissions=0, permissions=dict(live=False),
                     goal="Which tigerStripe do we use?", remaining_decisions=4)
        example = lab.hint(state)
        self.assertIn('"query":"tigerStripe"', example)
        self.assertNotIn("finish", example)
        self.assertNotIn("change", example)
        for extra in (dict(goal="Which tigerStripe or birdColor?"), dict(goal="No symbol"),
                      dict(goal="A"*65), dict(permissions=dict(live=True)), dict(base="r1"),
                      dict(remaining_decisions=3), dict(omissions=1), dict(continued=True),
                      dict(recent=[{}]), dict(response="coaching"), dict(guidance="recovery")):
            self.assertEqual(lab.hint(dict(state, **extra)), "")
        for name, task in lab.TRIALS:
            case = lab.CASES[name]
            self.assertEqual(set(lab.IDENTIFIER.findall(case[task])), {case["symbol"]})
            self.assertTrue(0 < lab.example_size(case, task) <= 256)
            self.assertEqual(sum(t.count(case["symbol"]) for t in case["files"].values()), 1)

    def test_no_token_guess_on_incomplete_observation(self):
        failed = dict(self.rows[0], usage=dict(input_tokens=None, output_tokens=None,
                                               local_requests=1, reported_turns=0))
        summary = lab.summary([failed])
        self.assertFalse(summary["complete"])
        self.assertIsNone(summary["reported"]["input_tokens"])
        self.assertIsNone(summary["reported"]["output_tokens"])

    def test_tamper_after_record_digest(self):
        records = list(map(json.loads, (ARCHIVE/"scripted.jsonl").read_bytes().splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"trial.jsonl"
            for change in (
                lambda r: r[0]["config"].update(binary="0"*64),
                lambda r: r[1].update(host_changes=True),
                lambda r: r[1]["usage"].update(guest_attempts=1),
                lambda r: r[1]["usage"].update(reported_turns=0),
                lambda r: r[1]["actions"][0].update(extra=30),
                lambda r: r[2].update(backups=[]),
                lambda r: r[2]["grade"].update(delivered=False),
                lambda r: r[-1]["summary"].update(attempts=7),
                lambda r: r.pop(2),
            ):
                rows = deepcopy(records)
                change(rows)
                data = b"".join(map(lab.wire, rows[:-1]))
                rows[-1]["digest"] = lab.sha(data)
                path.write_bytes(data + lab.wire(rows[-1]))
                with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                    lab.audit(path)


if __name__ == "__main__":
    unittest.main()

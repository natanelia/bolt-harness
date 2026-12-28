import json
from pathlib import Path
import unittest


class FixtureTest(unittest.TestCase):
    def test_cases(self):
        cases = json.loads(Path(__file__).with_name("cases.json").read_text("utf-8"))
        self.assertEqual([c["id"] for c in cases], [f"h{i:02}" for i in range(1, 9)])
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertEqual(set(case), {"id", "files", "question", "expected", "path", "line"})
                files = case["files"]
                self.assertIn(len(files), range(2, 5))
                for name, source in files.items():
                    self.assertRegex(name, r"^[A-Za-z0-9_]+\.(py|js|ts)\Z")
                    self.assertRegex(source, r"^[ -~\n]+\n\Z")
                    self.assertNotIn("```", source)
                question, expected = case["question"], case["expected"]
                self.assertIn(case["path"], question)
                self.assertRegex(expected, r"^[A-Za-z0-9]+\Z")
                self.assertNotIn(expected, question)
                lines = files[case["path"]].splitlines()
                self.assertIs(type(case["line"]), int)
                self.assertIn(case["line"], range(1, len(lines) + 1))
                self.assertIn(expected, lines[case["line"] - 1])
                self.assertEqual(sum(s.count(expected) for s in files.values()), 1)


if __name__ == "__main__":
    unittest.main()

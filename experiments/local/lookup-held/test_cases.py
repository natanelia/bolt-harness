"""Check the sealed fixture as text. Never load or run a sample project."""

import hashlib
import json
import re
import unittest
from collections import Counter
from pathlib import Path


DATA = Path(__file__).with_name("cases.json").read_bytes()
CASES = json.loads(DATA.decode("utf-8"))
LANGUAGES = ("py", "js", "ts")


class CorpusTests(unittest.TestCase):
    def test_unique_cases(self):
        self.assertIsInstance(CASES, list)
        self.assertEqual([row["id"] for row in CASES],
                         [f"h{i:02d}" for i in range(1, 25)])
        self.assertEqual(len({row["question"] for row in CASES}), 24)
        self.assertEqual(len({row["path"] for row in CASES}), 24)
        self.assertEqual(len({row["expected"] for row in CASES
                              if row["expected"] is not None}), 18)

    def test_projects_and_references(self):
        for row in CASES:
            with self.subTest(case=row["id"]):
                self.assertEqual(set(row), {
                    "id", "files", "question", "expected", "path", "line"
                })
                files = row["files"]
                self.assertIsInstance(files, dict)
                self.assertIn(len(files), (1, 2))
                self.assertIn(row["path"], files)
                question = row["question"]
                self.assertIsInstance(question, str)
                self.assertEqual(question.count("@"), 1)
                self.assertIn("@./" + row["path"], question)
                self.assertIn("abstain", question.lower())
                for name, source in files.items():
                    self.assertRegex(name, r"^[A-Za-z][A-Za-z0-9_]*\.(py|js|ts)\Z")
                    self.assertEqual(question.count(name), int(name == row["path"]))
                    self.assertLessEqual(len(source.encode("utf-8")), 2048)
                    self.assertIn(len(source.splitlines()), range(3, 29))

    def test_citations(self):
        for row in CASES:
            with self.subTest(case=row["id"]):
                value, line = row["expected"], row["line"]
                if value is None:
                    self.assertIsNone(line)
                    continue
                self.assertIs(type(line), int)
                self.assertGreater(line, 0)
                self.assertRegex(value, r"^[ -~]{1,36}\Z")
                exact = re.escape(value)
                if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
                    literal = re.compile(rf"(?<![\w.]){exact}(?![\w.])")
                else:
                    literal = re.compile(rf"""(['"]){exact}\1""")
                matches = [
                    (path, number)
                    for path, source in row["files"].items()
                    for number, text in enumerate(source.splitlines(), start=1)
                    for _ in literal.finditer(text)
                ]
                self.assertEqual(matches, [(row["path"], line)])

    def test_balance(self):
        counts = Counter((Path(row["path"]).suffix[1:], len(row["files"]),
                          row["expected"] is None) for row in CASES)
        self.assertEqual(counts, {
            (language, size, missing): 1 if missing else 3
            for language in LANGUAGES
            for size in (1, 2)
            for missing in (False, True)
        })


if __name__ == "__main__":
    print("cases.json SHA256", hashlib.sha256(DATA).hexdigest())
    unittest.main()

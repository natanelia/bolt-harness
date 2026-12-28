"""Check the frozen holdout as data. Never import or run project files."""

import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unittest


def distinct_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return data


RAW = Path(__file__).with_name("cases.json").read_bytes()
CASES = json.loads(RAW, object_pairs_hook=distinct_keys)
NAME = re.compile(r"[A-Za-z0-9_]+\.(?:py|js|ts)")
PRINTABLE = re.compile(r"[ -~]+")


class HoldoutTests(unittest.TestCase):
    def test_revision(self):
        self.assertEqual(
            hashlib.sha256(RAW).hexdigest(),
            "1efdc54a2a652838f05d7ee18981b13f452af9da4e1454c2302b67fff36b1a58",
        )

    def test_schema_and_balance(self):
        self.assertIs(type(CASES), list)
        self.assertEqual([c["id"] for c in CASES], [f"q{i:02}" for i in range(1, 13)])
        distribution = Counter()
        for c in CASES:
            with self.subTest(case=c["id"]):
                self.assertEqual(set(c), {"id", "files", "question", "expected", "path", "line"})
                files = c["files"]
                self.assertIs(type(files), dict)
                self.assertIn(c["path"], files)
                self.assertIs(type(c["line"]), int)
                ext = Path(c["path"]).suffix
                self.assertEqual({Path(name).suffix for name in files}, {ext})
                distribution[len(files), ext] += 1
        self.assertEqual(distribution, {(n, e): 2 for n in (1, 2) for e in (".js", ".ts", ".py")})
        self.assertEqual(sum(next(iter(c["files"])) != c["path"] for c in CASES), 3)

    def test_source_format(self):
        for c in CASES:
            for name, source in c["files"].items():
                with self.subTest(case=c["id"], file=name):
                    self.assertIsNotNone(NAME.fullmatch(name))
                    self.assertLess(len(source.encode("ascii")), 1500)
                    self.assertIsNotNone(re.fullmatch(r"(?:[ -~]*\n){3,16}", source))
                    if name.endswith(".py"):
                        ast.parse(source)

    def test_questions(self):
        self.assertEqual(len({c["question"] for c in CASES}), len(CASES))
        for c in CASES:
            with self.subTest(case=c["id"]):
                q = c["question"]
                self.assertIsNotNone(PRINTABLE.fullmatch(q))
                self.assertLessEqual(len(q), 275)
                self.assertNotRegex(q, r"[/@]")
                self.assertEqual(NAME.findall(q), [c["path"]])
                self.assertRegex(q, r"\bonly (?:with )?the exact unquoted value\b")
                self.assertRegex(q, r"\bone file:line (?:source )?citation\.")
                self.assertEqual(q.count("file:line"), 1)

    def test_unique_grounding_and_no_leaks(self):
        values = {c["expected"].lower() for c in CASES}
        self.assertEqual(len(values), len(CASES))
        for c in CASES:
            with self.subTest(case=c["id"]):
                answer = c["expected"]
                self.assertIsNotNone(re.fullmatch("[a-zA-Z0-9]{2,24}", answer))
                hits = []
                for project in CASES:
                    self.assertNotIn(answer.lower(), project["question"].lower())
                    for name, source in project["files"].items():
                        self.assertNotIn(answer.lower(), name.lower())
                        for number, line in enumerate(source.splitlines(), start=1):
                            for _ in re.finditer(re.escape(answer), line, re.I):
                                hits.append((project["id"], name, number))
                self.assertEqual(hits, [(c["id"], c["path"], c["line"])])
                line = c["files"][c["path"]].splitlines()[c["line"] - 1]
                literal = re.escape(answer)
                if not answer.isdigit():
                    literal = r"""(['"])""" + literal + r"\1"
                self.assertRegex(line, r"[:=]\s*" + literal + r"(?=\s*(?:$|[,;)]))")


if __name__ == "__main__":
    unittest.main()

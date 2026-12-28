"""Standalone synthetic tests. No I/O beyond this directory and the Python standard library."""
import ast
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import unittest
from unittest.mock import patch


spec = spec_from_file_location("marked_grade", Path(__file__).with_name("grade.py"))
oracle = module_from_spec(spec)
spec.loader.exec_module(oracle)


def evidence(case):
    path, line = case["path"], case["line"]
    if case["kind"] == "read":
        return dict(exit_code=0, answer=f"{case['value']} {path}:{line}", citations=[(path, line, line)],
                    edited=None, closed=True, untouched=True)
    body = case["files"][path].splitlines()
    body[line - 1] = case["new"]
    return dict(exit_code=5, answer="Private change ready.", citations=[],
                edited={path: "\n".join(body) + "\n"}, closed=True, untouched=True)


def check(case, **overrides):
    return oracle.score(case, **dict(evidence(case), **overrides))


class Fixtures(unittest.TestCase):
    def test_balance_and_paths(self):
        items = oracle.cases()
        self.assertEqual(len({c["id"] for c in items}), 12)
        self.assertEqual(len({c["path"] for c in items}), 12)
        counts = Counter()
        for c in items:
            path = c["path"]
            self.assertRegex(path, r"^\.\./other/[\w-]+\.(ts|js|py)$")
            leaf = path.split("/")[-1]
            self.assertEqual(set(c["files"]), {path, leaf})
            self.assertNotEqual(c["files"][path], c["files"][leaf])
            counts[(c["kind"], Path(leaf).suffix, path + ":" in c["question"])] += 1
        self.assertEqual(counts, Counter((kind, suffix, marked) for kind in ("read", "edit")
                                         for suffix in (".ts", ".js", ".py") for marked in (True, False)))

    def test_unmark_only_the_reference(self):
        for c in oracle.cases():
            q, p = c["question"], c["path"]
            self.assertEqual((q.count("@"), q.count(p), q.count("../")), (1, 1, 1))
            token, = [s for s in q.split() if s.startswith("@")]
            self.assertRegex(token, "^@" + re.escape(p) + r"(?::\d+(?:-\d+)?)?$")
            self.assertEqual(c["plain"], q.replace(token, p))
            if ":" in token:
                limits = list(map(int, token.split(":")[1].split("-")))
                self.assertLessEqual(limits[0], c["line"])
                self.assertLessEqual(c["line"], limits[-1])
                self.assertLessEqual(limits[-1] - limits[0], 2)

    def test_exact_target_and_preservation(self):
        for c in oracle.cases():
            original = c["files"][c["path"]]
            lines = original.splitlines(keepends=True)
            i = c["line"] - 1
            if c["kind"] == "read":
                value = c["value"]
                self.assertRegex(value, r"^(?:[a-zA-Z][a-zA-Z0-9]*|[0-9]+)$")
                self.assertIn(value if value.isdigit() else f'"{value}"', lines[i])
                self.assertEqual(c["answer"], evidence(c)["answer"])
            else:
                self.assertEqual(lines[i], c["old"] + "\n")
                changed = c["after"].splitlines(keepends=True)
                self.assertEqual(len(lines), len(changed))
                self.assertEqual([j for j in range(len(lines)) if changed[j] != lines[j]], [i])
                self.assertEqual(changed[i], c["new"] + "\n")
            if c["path"].endswith(".py"):
                for text in c["files"].values():
                    ast.parse(text)
                if c["after"]:
                    ast.parse(c["after"])

    def test_seal_and_copy_isolation(self):
        with patch.object(Path, "read_bytes", return_value=b"[]"):
            with self.assertRaises(ValueError):
                oracle._load()
        for case in oracle.cases():
            result = evidence(case)
            case["files"].clear()
            self.assertIs(oracle.score(case, **result), False)
        self.assertTrue(all(check(c) for c in oracle.cases()))


class Grading(unittest.TestCase):
    def test_correct_results_and_plain_requests(self):
        for c in oracle.cases():
            self.assertIs(check(c), True)
            self.assertIs(check(dict(c, question=c["plain"])), True)
            path = c["path"]
            whole = [[path, 1, c["files"][path].count("\n")]]
            self.assertIs(check(c, citations=whole), True)
            if c["kind"] == "read":
                self.assertIs(check(c, edited={}), True)

    def test_answer_alone_or_weak_format(self):
        for c in oracle.cases():
            if c["kind"] == "read":
                value, trail = c["answer"].split(" ")
                for answer in (value, trail, c["answer"] + "\n", " " + c["answer"], f"{value}  {trail}",
                               f'"{value}" {trail}', f"{value} {trail}.", f"{value} {trail.rsplit('/', 1)[-1]}",
                               f"other {trail}", f"{value} {c['path']}:{c['line'] + 1}"):
                    self.assertIs(check(c, answer=answer), False)
                self.assertIs(check(c, citations=[]), False)
                self.assertIs(check(c, edited={c["path"]: "changed"}), False)

    def test_invalid_stale_or_extraneous_citations(self):
        for c in oracle.cases():
            path, line = c["path"], c["line"]
            size = c["files"][path].count("\n")
            stale = 2 if line == 1 else 1
            valid = (path, line, line)
            for invalid in ((path, stale, stale), (path.split("/")[-1], line, line),
                            ("/work/other/" + path.split("/")[-1], line, line), (path, 1, size + 1),
                            (path, 0, line), (path, True, line), (path, line, float(line)), (path, line),
                            (path, line, line, "extra"), None, "s1", {}):
                self.assertIs(check(c, citations=[invalid]), False)
                self.assertIs(check(c, citations=[valid, invalid]), False)
            self.assertIs(check(c, citations=valid), False)

    def test_wrong_file_additional_edit_and_newline_changes(self):
        for c in oracle.cases():
            if c["kind"] == "edit":
                path, expected = c["path"], c["after"]
                leaf = path.split("/")[-1]
                extra = expected.splitlines(keepends=True)
                extra[0 if c["line"] != 1 else 1] += "\n"
                for change in (None, {}, {path: c["files"][path]}, {path: expected.rstrip()},
                               {path: expected.replace("\n", "\r\n")}, {path: "".join(extra)},
                               {leaf: expected}, {path: expected, leaf: "changed"}, {path: expected, "extra": ""}):
                    self.assertIs(check(c, edited=change), False)

    def test_interruptions_and_missing_values(self):
        for c in oracle.cases():
            for code in (1, 2, 3, 4, 130, None, False, 5 if c["kind"] == "read" else 0):
                self.assertIs(check(c, exit_code=code), False)
            for flag in ("closed", "untouched"):
                for val in (False, None, 1, "true"):
                    self.assertIs(check(c, **{flag: val}), False)
            for answer in (None, "", "   ", 42):
                self.assertIs(check(c, answer=answer), False)
            self.assertIs(check(c, citations=None), False)
            self.assertIs(oracle.score({}, **evidence(c)), False)
            self.assertIs(oracle.score(None, **evidence(c)), False)

    def test_forged_expected_data(self):
        for c in oracle.cases():
            if c["kind"] == "read":
                self.assertIs(check(dict(c, answer="forged"), answer="forged"), False)
            else:
                self.assertIs(check(dict(c, after="forged"), edited={c["path"]: "forged"}), False)
            self.assertIs(oracle.score(dict(c, id="other"), **evidence(c)), False)
            self.assertIs(oracle.score(dict(c, question="different"), **evidence(c)), False)


if __name__ == "__main__":
    unittest.main()

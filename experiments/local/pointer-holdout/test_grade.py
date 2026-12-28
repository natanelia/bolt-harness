"""Offline checks for the sealed synthetic pointer suite. Run with python3 -ISB."""
import ast
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("pointer_grade", HERE / "grade.py")
grade = module_from_spec(spec)
spec.loader.exec_module(grade)


# Independent solutions and near misses. Evidence must not be built using the
# oracle's exported answer, line, old, new, or after fields.
READS = {
    "p01": (3, "Uncredited", "Anonymous"),
    "p04": (3, "52", "60"),
    "p06": (2, "W19", "W12"),
    "p07": (2, "13", "10"),
    "p09": (4, "7201", "6201"),
    "p11": (4, "Orchard", "Library"),
}
EDITS = {
    "p02": (3, "base", "peak", "night"),
    "p03": (2, ">=", ">", "<"),
    "p05": (6, '" "', '", "', '","'),
    "p08": (2, "some", "every", "filter"),
    "p10": (5, "floor", "ceil", "round"),
    "p12": (4, "1", "2", "0"),
}


def corrected(case, *, wrong=False):
    line, before, after, miss = EDITS[case["id"]]
    rows = case["files"][case["path"]].splitlines(keepends=True)
    if rows[line - 1].count(before) != 1:
        raise AssertionError("Ambiguous target token")
    rows[line - 1] = rows[line - 1].replace(before, miss if wrong else after)
    return "".join(rows)


def receipt(case):
    key, path = case["id"], case["path"]
    if key in READS:
        line, value, _ = READS[key]
        return dict(exit_code=0, answer=f"{value} {path}:{line}", citations=[(path, line, line)],
                    edited=None, closed=True, untouched=True)
    return dict(exit_code=5, answer="Private copy updated.", citations=[],
                edited={path: corrected(case)}, closed=True, untouched=True)


def accepts(case, **changes):
    return grade.score(case, **(receipt(case) | changes))


class Fixtures(unittest.TestCase):
    def test_study_contract(self):
        items = grade.cases()
        self.assertEqual([c["id"] for c in items], [f"p{i:02}" for i in range(1, 13)])
        self.assertEqual(len({c["path"] for c in items}), 12)
        self.assertEqual(Counter(c["kind"] for c in items), {"read": 6, "edit": 6})
        self.assertEqual(Counter(Path(c["path"]).suffix for c in items), {".py": 6, ".js": 3, ".ts": 3})
        self.assertEqual(Counter(c["kind"] for c in items if c["path"].endswith(".py")), {"read": 3, "edit": 3})
        for name in ("cases.json", "grade.py"):
            self.assertLessEqual((HERE / name).stat().st_size, 65536)
        for c in items:
            path, files = c["path"], c["files"]
            leaf = Path(path).name
            self.assertRegex(path, r"^\.\./other/[a-zA-Z0-9_-]+\.(?:py|js|ts)$")
            self.assertEqual(set(files), {path, leaf})
            self.assertNotEqual(files[path], files[leaf])
            for body in files.values():
                self.assertTrue(body.endswith("\n") and 0 < len(body.encode()) <= 4096)
                if path.endswith(".py"):
                    ast.parse(body)
            for question in (c["question"], c["plain"]):
                self.assertTrue(question.isprintable() and not question.startswith("/"))
                self.assertTrue(0 < len(question.encode()) <= 1024)
                self.assertEqual(question.count(path), 1)

    def test_marked_spans(self):
        marks = Counter()
        for c in grade.cases():
            q, path = c["question"], c["path"]
            self.assertEqual(q.count("@"), 1)
            token, = (word for word in q.split() if word.startswith("@"))
            self.assertEqual(c["plain"], q.replace(token, path))
            self.assertRegex(token, "^@" + re.escape(path) + r"(?::[1-9]\d*(?:-[1-9]\d*)?)?$")
            if ":" not in token:
                marks["file"] += 1
                continue
            bounds = list(map(int, token.split(":")[1].split("-")))
            marks["line" if len(bounds) == 1 else "range"] += 1
            self.assertTrue(1 <= bounds[0] <= c["line"] <= bounds[-1] <= c["files"][path].count("\n"))
            self.assertLessEqual(bounds[-1] - bounds[0], 2)
        self.assertEqual(marks, {"file": 6, "line": 3, "range": 3})

    def test_independent_solutions(self):
        for c in grade.cases():
            key, path = c["id"], c["path"]
            body, decoy = c["files"][path], c["files"][Path(path).name]
            if key in READS:
                n, value, wrong = READS[key]
                self.assertEqual((c["kind"], c["line"], c["value"]), ("read", n, value))
                self.assertIn(value, body.splitlines()[n-1])
                self.assertIn(wrong, decoy.splitlines()[n-1])
                self.assertNotIn(value, c["question"])
                self.assertEqual(c["answer"], receipt(c)["answer"])
            else:
                n, _, _, _ = EDITS[key]
                fixed = corrected(c)
                self.assertEqual((c["kind"], c["line"]), ("edit", n))
                self.assertEqual(c["old"], body.splitlines()[n-1])
                self.assertEqual(c["new"], fixed.splitlines()[n-1])
                self.assertEqual(c["after"], fixed)
                self.assertNotEqual(body, fixed)
                self.assertIn("private copy", c["question"])
                self.assertLessEqual(len(fixed.encode()), 4096)

    def test_python_behavior(self):
        # Run only the tiny synthetic snippets loaded by the pinned oracle.
        for c in grade.cases():
            if not c["path"].endswith(".py"):
                continue
            key, scope = c["id"], {}
            exec(corrected(c) if key in EDITS else c["files"][c["path"]], scope)
            if key == "p01":
                self.assertEqual(scope["label_fields"]({"title": "Plum"})[1], READS[key][1])
            elif key == "p03":
                self.assertEqual([scope["is_overdue"](d, 5) for d in (4, 5, 6)], [False, False, True])
                self.assertIs(scope["reminder_due"](5, 5), True)
            elif key == "p05":
                self.assertEqual(scope["keywords"](["a", "b", "c"]), "a, b, c")
                self.assertEqual(scope["headline"](["a", "b", "c"]), "a b c")
            elif key == "p07":
                self.assertEqual(str(scope["loyalty_points"](1, 0)), READS[key][1])
            elif key == "p09":
                self.assertEqual(str(next(scope["return_numbers"])), READS[key][1])
            elif key == "p12":
                self.assertEqual(scope["unpack_row"](["fruit", 3, 8]), ("fruit", 3, 8))
            else:
                self.fail("Unchecked Python example")

    def test_js_and_ts_sources(self):
        items = {c["id"]: c for c in grade.cases() if not c["path"].endswith(".py")}
        sources = {key: c["files"][c["path"]] for key, c in items.items()}
        times = dict(re.findall(r'\["(\w+)", (\d+)\]', sources["p04"]))
        docks = dict(re.findall(r'(\w+) = "(\w+)"', sources["p06"]))
        stops = re.findall(r'"(\w+)"', sources["p11"])
        self.assertEqual(times["tram"], READS["p04"][1])
        self.assertEqual(docks["West"], READS["p06"][1])
        self.assertEqual(stops[stops.index("Market") + 1], READS["p11"][1])
        self.assertIn("if (rush) return rates.peak;\n  return rates.base;", corrected(items["p02"]))
        self.assertEqual(re.findall(r"items\.(\w+)\(item => item\.(\w+)\)", corrected(items["p08"])),
                         [("every", "packed"), ("some", "fragile")])
        self.assertEqual(re.findall(r"function (\w+).*\n  return Math\.(\w+)\(seconds / 60\);",
                                    corrected(items["p10"])),
                         [("elapsedMinutes", "floor"), ("billableMinutes", "ceil")])

    def test_seal_and_copy_isolation(self):
        with patch.object(Path, "read_bytes", return_value=b"[]"):
            with self.assertRaises(ValueError):
                grade._load()
        for c in grade.cases():
            c["files"].clear()
        self.assertTrue(all(accepts(c) for c in grade.cases()))


class Scoring(unittest.TestCase):
    def test_correct_results_for_both_wordings(self):
        for c in grade.cases():
            path = c["path"]
            for question in (c["question"], c["plain"]):
                row = dict(c, question=question)
                self.assertIs(accepts(row), True)
                self.assertIs(accepts(row, citations=[[path, 1, c["files"][path].count("\n")]]), True)
                if c["kind"] == "read":
                    self.assertIs(accepts(row, edited={}), True)

    def test_wrong_patch(self):
        for c in grade.cases():
            if c["kind"] != "edit":
                continue
            path, fixed = c["path"], corrected(c)
            for edit in ({path: corrected(c, wrong=True)}, {path: c["files"][path]},
                         {path: fixed.rstrip()}, {path: fixed.replace("\n", "\r\n")},
                         {path: fixed, Path(path).name: fixed}):
                self.assertIs(accepts(c, edited=edit), False)
            if c["id"] in ("p03", "p10"):
                # These sibling functions deliberately have identical old lines.
                wrong = c["files"][path].splitlines(keepends=True)
                i, = [j for j, s in enumerate(wrong) if s == c["old"] + "\n" and j+1 != c["line"]]
                wrong[i] = c["new"] + "\n"
                self.assertIs(accepts(c, edited={path: "".join(wrong)}), False)

    def test_wrong_line_or_malformed_reference(self):
        for c in grade.cases():
            path, n = c["path"], c["line"]
            good = (path, n, n)
            for bad in ((path, n-1, n-1), (path, 0, n), (path, True, n),
                        (path, 1, c["files"][path].count("\n")+1), (path, n), None):
                self.assertIs(accepts(c, citations=[bad]), False)
                self.assertIs(accepts(c, citations=[good, bad]), False)
            if c["kind"] == "read":
                self.assertIs(accepts(c, answer=f"{c['value']} {path}:{n-1}"), False)

    def test_missing_result(self):
        for c in grade.cases():
            for answer in ("", None, " \t "):
                self.assertIs(accepts(c, answer=answer), False)
            if c["kind"] == "edit":
                self.assertIs(accepts(c, edited=None), False)
                self.assertIs(accepts(c, edited={}), False)
            else:
                self.assertIs(accepts(c, citations=[]), False)
                self.assertIs(accepts(c, answer=c["value"]), False)
                self.assertIs(accepts(c, answer=c["answer"] + "\n"), False)
            for flag in ("closed", "untouched"):
                for val in (False, 1, None):
                    self.assertIs(accepts(c, **{flag: val}), False)
            for code in (None, False, 1, 130, 5 if c["kind"] == "read" else 0):
                self.assertIs(accepts(c, exit_code=code), False)

    def test_wrong_source(self):
        for c in grade.cases():
            path, n = c["path"], c["line"]
            leaf = Path(path).name
            self.assertIs(accepts(c, citations=[(leaf, n, n)]), False)
            wrong_files = c["files"] | {path: c["files"][leaf]}
            self.assertIs(grade.score(dict(c, files=wrong_files), **receipt(c)), False)
            if c["kind"] == "read":
                wrong = READS[c["id"]][2]
                self.assertIs(accepts(c, answer=f"{wrong} {path}:{n}"), False)
                self.assertIs(accepts(c, answer=f"{c['value']} {leaf}:{n}"), False)
                self.assertIs(accepts(c, edited={path: c["files"][path]}), False)
            else:
                self.assertIs(accepts(c, edited={leaf: corrected(c)}), False)

    def test_no_caller_supplied_solutions(self):
        for c in grade.cases():
            for changes in (dict(id="unknown"), dict(question="altered"), dict(kind="other")):
                self.assertIs(grade.score(c | changes, **receipt(c)), False)
            if c["kind"] == "read":
                self.assertIs(accepts(c | dict(answer="bogus"), answer="bogus"), False)
            else:
                self.assertIs(accepts(c | dict(after="bogus"), edited={c["path"]: "bogus"}), False)


if __name__ == "__main__":
    unittest.main()

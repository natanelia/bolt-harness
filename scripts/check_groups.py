#!/usr/bin/env python3
"""Exercise real isolated Python and JS test groups, without a model."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def case(binary, language, wrong):
    with tempfile.TemporaryDirectory(prefix="bh-group-") as temp:
        path = Path(temp)
        repo = path / "project"
        repo.mkdir()
        if language == "python":
            main, test, protect = "lanes.py", "test_case.py", "test_guard.py"
            before = "def drop(links):\n    return [p for p in links if p[0] != 'B']\n"
            good = before.replace("p[0] != 'B'", "'B' not in p")
            bad = "def drop(links):\n    return []\n"
            header = "import unittest\nfrom lanes import drop\nclass Case(unittest.TestCase):\n"
            focused = header + "    def test_stale(self):\n        self.assertEqual(drop(['AB']), [])\n"
            adjacent = header + "    def test_preserve(self):\n        self.assertEqual(drop(['AC']), ['AC'])\n"
        else:
            main, test, protect = "lanes.mjs", "case.test.mjs", "guard.test.mjs"
            before = "export const drop = links => links.filter(p => p[0] !== 'B');\n"
            good = before.replace("p[0] !== 'B'", "!p.includes('B')")
            bad = "export const drop = links => [];\n"
            header = "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport {drop} from './lanes.mjs';\n"
            focused = header + "test('stale', () => assert.deepEqual(drop(['AB']), []));\n"
            adjacent = header + "test('preserve', () => assert.deepEqual(drop(['AC']), ['AC']));\n"

        for name, body in [(main, before), (test, focused), (protect, adjacent)]:
            (repo / name).write_bytes(body.encode())
        patch = path / "edit.patch"
        after = bad if wrong else good
        patch.write_bytes("".join(difflib.unified_diff(
            before.splitlines(True), after.splitlines(True), "a/" + main, "b/" + main)).encode())

        def check(expected, *args):
            result = subprocess.run([binary, "--state", path / "state", "--json", "--timeout", "210", *args],
                                    cwd=repo, capture_output=True, text=True, timeout=230)
            events = [json.loads(line) for line in result.stdout.splitlines()]
            if result.returncode != expected or not events or events[-1]["event"] != "terminal":
                raise RuntimeError((language, wrong, result.returncode, result.stdout[-2500:], result.stderr[-500:]))
            return events[-1]["receipt"]

        expected = 1 if wrong else 0
        receipt = check(expected, "check", "--patch", patch, "--file", main, "--test", test,
                        "--regression", protect)
        assert receipt["usage"]["guest_attempts"] == 4
        assert receipt["usage"]["decisions"] == 0
        assert receipt["before"]["passed"] == 2
        assert receipt["after"]["passed"] == 2 - int(wrong)
        assert receipt["status"] == ("failed" if wrong else "verified")
        if wrong:
            assert receipt["after"]["example"]["path"] == protect
        assert not receipt["host_changes"]
        for name, body in [(main, before), (test, focused), (protect, adjacent)]:
            assert (repo / name).read_bytes() == body.encode()
        reviewed = check(expected, "review", receipt["task"])
        assert reviewed["after"] == receipt["after"]
        (repo / protect).write_bytes((adjacent + "\n").encode())
        stale = check(1 if wrong else 5, "review", receipt["task"])
        assert any(issue["status"] == "stale" for issue in stale["reasons"])
        return dict(language=language, wrong=wrong, receipt=receipt, rechecked=True, stale_blocked=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    evidence = {"binary": hashlib.sha256(binary.read_bytes()).hexdigest(), "results": []}
    for language in ["python", "javascript"]:
        for wrong in [False, True]:
            result = case(binary, language, wrong)
            evidence["results"].append(result)
            print(language, "clear-all" if wrong else "targeted", result["receipt"]["status"], flush=True)
    if args.out:
        with args.out.open("x") as out:
            json.dump(evidence, out, separators=(",", ":"))
            out.write("\n")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Exercise real isolated Python and JS test groups, without a model."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time


def case(binary, language, wrong, extra=(), scratch_witness=False):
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

        if scratch_witness:
            # Both members on both revisions must get new RAM and private tmpfs.
            if language == "python":
                witness = "        with open('/tmp/member-only', 'x') as marker:\n            marker.write('private')\n"
                focused = focused.replace("        self.assertEqual", witness + "        self.assertEqual")
                adjacent = adjacent.replace("        self.assertEqual", witness + "        self.assertEqual")
            else:
                witness = "import {writeFileSync} from 'node:fs';\nwriteFileSync('/tmp/member-only','private',{flag:'wx'});\n"
                focused = witness + focused
                adjacent = witness + adjacent
        for name, body in [(main, before), (test, focused), (protect, adjacent)]:
            (repo / name).write_bytes(body.encode())
        patch = path / "edit.patch"
        after = bad if wrong else good
        patch.write_bytes("".join(difflib.unified_diff(
            before.splitlines(True), after.splitlines(True), "a/" + main, "b/" + main)).encode())

        def check(expected, *args, trace=False):
            start = time.monotonic_ns()
            result = subprocess.run([binary, "--state", path / "state", "--json", "--timeout", "210", *extra, *args],
                                    cwd=repo, capture_output=True, text=True, timeout=230)
            wall_us = (time.monotonic_ns() - start) // 1000
            events = [json.loads(line) for line in result.stdout.splitlines()]
            if result.returncode != expected or not events or events[-1]["event"] != "terminal":
                raise RuntimeError((language, wrong, result.returncode, result.stdout[-2500:], result.stderr[-500:]))
            if trace:
                return events
            return events[-1]["receipt"], wall_us

        expected = 1 if wrong else 0
        receipt, wall_us = check(expected, "check", "--patch", patch, "--file", main, "--test", test,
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
        reviewed, review_us = check(expected, "review", receipt["task"])
        assert reviewed["after"] == receipt["after"]
        explanation = check(expected, "explain", receipt["task"], trace=True)
        spans = [e["data"] for e in explanation if e.get("operation") == "timing"]
        guests = [s for s in spans if s["operation"] in {"baseline", "candidate"}]
        assert len(guests) == 4
        times = [s["metrics"].get("guest") for s in guests]
        if any(times):
            assert all(times)
            restarts = [t.get("restarted", False) for t in times]
            assert restarts == [False, "--group-launcher" in extra] * 2
            assert len({s["metrics"]["effect_id"] for s in guests}) == (2 if "--group-launcher" in extra else 4)
            for span, durations in zip(guests, times):
                assert sum(v for k, v in durations.items() if k.endswith("_us") and v is not None) <= span["finish_us"] - span["start_us"]
            totals = receipt["critical_path"]["guest_host_intervals"]
            assert totals["samples"] == 4
            assert totals.get("restarts", 0) == sum(restarts)
            assert totals.get("restart_check_us", 0) == sum(t.get("restart_check_us", 0) for t in times)
            for key in ("pack_us", "create_us", "attach_us", "cleanup_us"):
                assert sum(t[key] or 0 for t in times) == totals[key]
        if "--group-launcher" in extra:
            recovery = check(0, "recover", receipt["task"], trace=True)[-1]["result"]
            assert recovery["state"] == "complete" and recovery["pending"] is None
            members = [e for e in recovery["events"] if e["kind"] == "guest_member"]
            assert [e["index"] for e in members] == [0, 1, 0, 1]
            assert [e["effect"] for e in members] == [s["metrics"]["effect_id"] for s in guests]
        (repo / protect).write_bytes((adjacent + "\n").encode())
        stale, _ = check(1 if wrong else 5, "review", receipt["task"])
        assert any(issue["status"] == "stale" for issue in stale["reasons"])
        return dict(language=language, wrong=wrong, receipt=receipt, rechecked=True, stale_blocked=True,
                    wall_us=wall_us, review_command_us=review_us, guest_spans=guests, scratch_witness=scratch_witness)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--group-launcher", action="store_true", help="Exercise the opt-in per-group launcher")
    parser.add_argument("--language", choices=["python", "javascript"], action="append")
    parser.add_argument("--variant", choices=["correct", "wrong"], action="append")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    evidence = {"binary": hashlib.sha256(binary.read_bytes()).hexdigest(), "results": []}
    for language in args.language or ["python", "javascript"]:
        for variant in args.variant or ["correct", "wrong"]:
            wrong = variant == "wrong"
            result = case(binary, language, wrong, ["--group-launcher"] if args.group_launcher else [])
            evidence["results"].append(result)
            print(language, "clear-all" if wrong else "targeted", result["receipt"]["status"],
                  round(result["wall_us"]/1e6, 3), "s", result["receipt"].get("critical_path", {}).get("guest_host_intervals"), flush=True)
    if args.out:
        with args.out.open("x") as out:
            json.dump(evidence, out, separators=(",", ":"))
            out.write("\n")


if __name__ == "__main__":
    main()

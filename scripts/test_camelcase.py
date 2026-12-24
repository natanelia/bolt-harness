"""Audit the recorded JavaScript repair without executing the project."""
import hashlib
import json
from copy import deepcopy
import re
import unittest

from check_evidence import digest
from compare import ROOT, sha, terminal
from compare_task_launchers import check_trace


FIXTURE = ROOT / "tests/fixtures/camelcase"
RESULT = ROOT / "evidence/development/camelcase"


def file(name):
    return json.loads((FIXTURE/(name+".json")).read_bytes())


def rows(name):
    return terminal((RESULT/(name+".jsonl")).read_bytes())


def blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


class AccentBoundary(unittest.TestCase):
    def patched(self, name):
        # Strictly reconstruct the reviewed single-file fixtures as bytes.
        # No source is imported and no checkout files are written.
        original = (FIXTURE/"index.js").read_bytes().splitlines(keepends=True)
        lines = (FIXTURE/(name+".patch")).read_bytes().splitlines(keepends=True)
        self.assertEqual(lines[:2], [b"--- a/index.js\n", b"+++ b/index.js\n"])
        target, old, pos = [], 0, 2
        while pos < len(lines):
            match = re.fullmatch(rb"@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", lines[pos])
            self.assertIsNotNone(match)
            start, count, current, size = map(int, match.groups())
            self.assertGreaterEqual(start-1, old)
            target.extend(original[old:start-1])
            old = start-1
            self.assertEqual(current-1, len(target))
            pos += 1
            while pos < len(lines) and not lines[pos].startswith(b"@@"):
                line = lines[pos]
                self.assertIn(line[:1], (b" ", b"-", b"+"))
                if not line.startswith(b"+"):
                    self.assertEqual(original[old], line[1:])
                    old += 1
                if not line.startswith(b"-"):
                    target.append(line[1:])
                pos += 1
            self.assertEqual(start-1+count, old)
            self.assertEqual(current-1+size, len(target))
        return b"".join(target+original[old:])

    def test_sources(self):
        self.assertEqual("a324a32a3646a37880875203fc1df3fecfa7d233", blob(self.patched("issue")))
        self.assertEqual("be74ff32725e11a1b5e6fe301fecc6bc6c8b5a64", blob(self.patched("release")))
        self.assertEqual(self.patched("release"), self.patched("canonical-release"))
        self.assertNotEqual(self.patched("codex"), self.patched("issue"))
        self.assertEqual("18bd32b0b55000b56f66657b9314464ac9e8510d", blob((FIXTURE/"index.js").read_bytes()))
        self.assertEqual("fa7ceba3eb4a9657a9db7f3ffca4e4e97a9019de", blob((FIXTURE/"license").read_bytes()))
        self.assertEqual("f17d80b9be267c855de0eeef5644c70eca1ec56aff96da5e689e60f5929fad6e",
                         sha(FIXTURE/"acceptance.json"))
        self.assertEqual("7e5c3e99c003110c80ca7546bcf5be4e9e6f71c5aca96600e3dba055cc856516",
                         sha(FIXTURE/"issue.patch"))
        self.assertEqual("c6ea071f359f4169527d9f7bd2f15f2719eb390ad7c3f4d3a3144a73a89ccbb9",
                         sha(FIXTURE/"release.patch"))

    def test_first_repair(self):
        events = rows("repair")
        actions = list(map(json.loads, (FIXTURE/"actions.jsonl").read_bytes().splitlines()))
        self.assertEqual(["inspect", "change", "finish"], [a["op"] for a in actions])
        r = events[-1]["receipt"]
        self.assertEqual(("verified", 0, "session"), (r["status"], r["exit"], r["provider"]))
        self.assertEqual((3, 1, 2), tuple(r["usage"][k] for k in ("decisions", "edits", "guest_attempts")))
        self.assertEqual(0, sum(r["usage"][k] for k in ("api_key_calls", "chatgpt_requests", "codex_invocations")))
        self.assertFalse(r["host_changes"] or r["unresolved_effects"])
        self.assertEqual(22, r["before"]["passed"])
        self.assertEqual((22, 22), (r["after"]["passed"], r["after"]["total"]))
        self.assertEqual("cafe\u0301bar", r["before"]["example"]["actual"])
        self.assertEqual("cafe\u0301Bar", r["after"]["example"]["actual"])
        self.assertEqual(actions[-1]["answer"], r["answer"])
        self.assertEqual(r["candidate"], r["references"][0]["revision"])
        self.assertEqual("index.js", r["references"][0]["path"])
        turns = [e for e in events if e["event"] == "decision_required"]
        self.assertEqual([1, 2, 3], [t["turn"] for t in turns])
        self.assertEqual(0, turns[-1]["edits_left"])
        self.assertNotIn("change", turns[-1]["allowed"])
        self.assertEqual("explain_change", turns[-1]["pending"])
        evidence = [e["data"] for e in events if e.get("operation") == "evidence"]
        self.assertEqual(evidence, [r["before"], r["after"]])
        check_trace(r, rows("explain"), rows("recover"), "per_task", evidence)
        reviewed = rows("review")
        patch = "".join(e["part"] for e in reviewed if e["event"] == "patch")
        self.assertEqual((FIXTURE/"codex.patch").read_bytes(), patch.encode())
        self.assertEqual(r, reviewed[-1]["receipt"])
        self.assertEqual(r["candidate"], rows("export")[-1]["result"]["revision"])

    def test_expected_value_revision(self):
        draft = file("draft")
        control = file("control")
        self.assertEqual(file("acceptance")["cases"], draft["cases"][:22])
        self.assertEqual(32, len(draft["cases"]))
        amended = deepcopy(draft)
        amended["cases"][25]["after"] = "foo2e\u0301Bar"
        self.assertEqual("foo2E\u0301Bar", draft["cases"][25]["after"])
        self.assertEqual(amended, file("extended"))
        self.assertEqual(amended["cases"][25], control["cases"][-1])
        original = rows("control-release")[-1]["receipt"]
        self.assertEqual((5, 5), (original["before"]["passed"], original["after"]["passed"]))
        self.assertEqual([case["before"] for case in control["cases"][:4]],
                         ["foo2éBar", "foo2eBar", "foo2éBar", "foo2Ébar"])

    def test_scopes_and_exact_patch_ids(self):
        repair = rows("repair")[-1]["receipt"]
        candidates = {"codex": repair["candidate"]}
        for contract, expected in [("draft", (23, 27, 31)), ("extended", (22, 28, 32))]:
            cases = file(contract)["cases"]
            inputs = {}
            clauses = set()
            for patch, passed in zip(("codex", "issue", "release"), expected, strict=True):
                events = rows(contract+"-"+patch)
                r = events[-1]["receipt"]
                grades = [e["data"] for e in events if e.get("operation") == "evidence"]
                self.assertEqual([r["before"], r["after"]], grades)
                self.assertEqual(repair["base"], r["base"])
                self.assertEqual(repair["checker"], r["checker"])
                self.assertEqual(candidates.setdefault(patch, r["candidate"]), r["candidate"])
                self.assertNotEqual(repair["contract"], r["contract"])
                clauses.add(r["contract"])
                canonical = "canonical-release" if patch == "release" else patch
                body = (FIXTURE/(canonical+".patch")).read_text()
                self.assertEqual(digest("bolt.patch/1", json.dumps(body, ensure_ascii=False).encode()), r["patch_digest"])
                self.assertEqual(32, r["before"]["passed"])
                self.assertEqual(inputs.setdefault("before", r["before"]), r["before"])
                self.assertEqual((passed, 32, 0), tuple(r["after"][k] for k in ("passed","total","skips")))
                self.assertEqual(("verified", 0) if passed == 32 else ("failed", 1), (r["status"], r["exit"]))
                self.assertEqual(0, r["usage"]["decisions"])
                self.assertEqual("none", r["provider"])
                self.assertFalse(r["unresolved_effects"] or r["host_changes"])
                self.assertEqual(2, r["usage"]["guest_attempts"])
                self.assertEqual(passed == 32, r["first_eligible_us"] is not None)
                self.assertEqual(32-passed, len(r["after"]["failures"]))
                self.assertTrue(set(r["after"]["failures"]).issubset({c["name"] for c in cases[22:]}))
            self.assertEqual(1, len(clauses))
        self.assertEqual(3, len(set(candidates.values())))


if __name__ == "__main__":
    unittest.main()

"""Verify paired cold starts, the private repair and interruption evidence offline."""
import contextlib
from copy import deepcopy
import io
import json
import unittest

import compare_task_launchers as bench

FOLDER = bench.ROOT/"evidence/development/task-launchers"
PAIRS = FOLDER/"repairs"


def load(dest, label):
    return bench.terminal((dest/(label+".jsonl")).read_bytes())


class Launchers(unittest.TestCase):
    def test_replay(self):
        with contextlib.redirect_stdout(io.StringIO()):
            bench.replay(PAIRS)
        for case in bench.CASES:
            for name in bench.CASES[case]:
                arms = [arm for _, c, arm in bench.order(2, case) if c == name]
                self.assertEqual(4, len(arms))
                self.assertNotEqual(arms[0], arms[1])
                self.assertEqual(arms[:2], list(reversed(arms[2:])))

    def test_trace_controls(self):
        dest = PAIRS/"0-repair-per_task"
        rows = load(dest, "run")
        r = rows[-1]["receipt"]
        grades = [x["data"] for x in rows if x.get("operation") == "evidence"]
        for bad in ("restart", "duplicate", "unknown", "same", "overlap", "early", "missing"):
            with self.subTest(case=bad), self.assertRaises(ValueError):
                trace, recovery = load(dest, "explain"), load(dest, "recover")
                spans = [e["data"] for e in trace if e.get("operation") == "timing"]
                guests = [s for s in spans if s["operation"] in ("baseline", "candidate")]
                retired, = [s for s in spans if s["operation"] == "launcher_cleanup"]
                history = recovery[-1]["result"]
                if bad == "restart":
                    guests[1]["metrics"]["guest"]["restarted"] = False
                elif bad == "duplicate":
                    guests[-1]["metrics"]["effect_id"] = guests[0]["metrics"]["effect_id"]
                elif bad == "unknown":
                    history["launcher"] = "f"*32
                elif bad == "same":
                    guests[2]["revision"] = guests[0]["revision"]
                elif bad == "overlap":
                    retired["start_us"] = guests[-1]["finish_us"] - 1
                elif bad == "early":
                    retired["finish_us"] = r["first_eligible_us"] + 1
                elif bad == "missing":
                    history["events"] = [s for s in history["events"] if s["kind"] != "retired"]
                bench.check_trace(r, trace, recovery, "per_task", grades)

    def test_pair_equivalence_includes_inventory_and_result(self):
        r = load(PAIRS/"1-repair-per_task", "run")[-1]["receipt"]
        for key in ("after", "checker", "contract", "before", "candidate", "runner", "status", "usage"):
            bad = deepcopy(r)
            bad[key] = None
            with self.subTest(key=key), self.assertRaises(ValueError):
                bench.equivalent(r, bad)

    def test_fresh_scratch_across_revisions_and_language_specific_groups(self):
        cases = {(lang, wrong) for lang in ("python","javascript") for wrong in (True,False)}
        rows = json.loads((FOLDER/"groups.json").read_bytes())
        self.assertEqual(json.loads((PAIRS/"results.jsonl").read_bytes().splitlines()[0])["binary"],
                         rows["binary"])
        for result in rows["results"]:
            wrong = result["wrong"]
            cases.remove((result["language"], wrong))
            r = result["receipt"]
            self.assertTrue(result["scratch_witness"] and result["stale_blocked"] and result["rechecked"])
            self.assertEqual(("failed", 1) if wrong else ("verified", 0), (r["status"], r["exit"]))
            self.assertEqual(1 if wrong else 2, r["after"]["passed"])
            self.assertEqual(2, r["before"]["passed"])
            self.assertFalse(r["unresolved_effects"] or r["host_changes"])
            starts = result["guest_spans"]
            self.assertEqual([r["base"]]*2 + [r["candidate"]]*2, [s["revision"] for s in starts])
            self.assertEqual(4, len({s["metrics"]["effect_id"] for s in starts}))
            self.assertEqual([False, True, True, True],
                             [s["metrics"]["guest"].get("restarted", False) for s in starts])
            self.assertEqual(3, r["critical_path"]["guest_host_intervals"]["restarts"])
        self.assertFalse(cases)

    def test_interruption_outcomes(self):
        dest = FOLDER/"stops"
        cases = {"cancel": ("cancelled", 130), "changed": ("stale", 5), "disconnect": ("partial", 5)}
        for raw in (dest/"outcomes.jsonl").read_text().splitlines():
            row = json.loads(raw)
            name = row["case"]
            path = dest/name
            r = load(path, "run")[-1]["receipt"]
            self.assertEqual(cases.pop(name), (r["status"], r["exit"]))
            self.assertEqual((row["status"], row["exit"]), (r["status"], r["exit"]))
            self.assertEqual(bench.sha(path/"run.jsonl"), row["receipt"])
            self.assertEqual(1, r["usage"]["guest_attempts"])
            self.assertFalse(r["unresolved_effects"] or r["host_changes"] or r["candidate"])
            history = load(path, "recover")[-1]["result"]
            self.assertEqual(r["status"], history["recorded"])
            self.assertIsNone(history["launcher"])
            self.assertIsNone(history["pending"])
            self.assertEqual(row["records"], [s["kind"] for s in history["events"]])
            self.assertEqual(0, history["effects_replayed"] + history["grants_restored"])
            if name != "changed":
                bench.check_trace(r, load(path, "explain"), load(path, "recover"), "per_task", [r["before"]])
        self.assertFalse(cases)


if __name__ == "__main__":
    unittest.main()

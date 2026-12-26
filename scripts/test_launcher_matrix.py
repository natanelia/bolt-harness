"""Recheck the saved offline launcher matrix without Docker or a model."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "development" / "engine"


def identity(item):
    r = item["receipt"]
    return (r["contract"], r["checker"], r["base"], r["candidate"], r["patch_digest"],
            r["before"]["observed_digest"], r["after"]["observed_digest"])


class LauncherMatrix(unittest.TestCase):
    def test_same_cases_on_every_launcher(self):
        _, build = map(json.loads, (ROOT / "00b09f3.jsonl").read_text().splitlines())
        seen = {}
        tasks, effects = set(), set()
        for mode in ("default", "group", "task"):
            data = json.loads((ROOT / f"groups-{mode}.json").read_bytes())
            self.assertEqual(data["binary"], build["sha256"])
            self.assertEqual([(x["language"], x["wrong"]) for x in data["results"]],
                             [(lang, wrong) for lang in ("python", "javascript") for wrong in (False, True)])
            for x in data["results"]:
                language, wrong = x["language"], x["wrong"]
                with self.subTest(launcher=mode, language=language, wrong=wrong):
                    self.assertEqual(identity(x), seen.setdefault((language, wrong), identity(x)))
                    self.assertTrue(x["scratch_witness"] and x["rechecked"] and x["stale_blocked"])
                    r = x["receipt"]
                    self.assertNotIn(r["task"], tasks)
                    tasks.add(r["task"])
                    self.assertEqual(r["schema"], "bolt.receipt/1")
                    self.assertEqual(r["guest_profile"], "linux-amd64/qemu-checkpoint/1")
                    for key in ("task", "group"):
                        self.assertIs(r["limits"].get(key + "_launcher", False), mode == key)
                    self.assertEqual(r["status"], "failed" if wrong else "verified")
                    self.assertEqual(r["exit"], int(wrong))
                    self.assertEqual(r["unresolved_effects"], [])
                    self.assertFalse(r["host_changes"])
                    self.assertEqual(r["usage"]["guest_attempts"], 4)
                    for key in ("decisions", "api_key_calls", "chatgpt_requests", "billed_microusd"):
                        self.assertEqual(r["usage"][key], 0)
                    for phase, revision, passed in (("before", "base", 2), ("after", "candidate", 2 - int(wrong))):
                        result = r[phase]
                        self.assertEqual(result["contract"], r["contract"])
                        self.assertEqual(result["revision"], r[revision])
                        self.assertEqual((result["total"], result["passed"], result["skips"]), (2, passed, 0))
                    self.assertEqual(r["before"]["example"]["actual"], "assertion")
                    if wrong:
                        guard = "test_guard.py" if language == "python" else "guard.test.mjs"
                        self.assertEqual(r["after"]["example"]["path"], guard)
                    else:
                        self.assertEqual(r["after"]["example"]["actual"], "pass")
                    spans = x["guest_spans"]
                    self.assertEqual([s["operation"] for s in spans], ["baseline"] * 2 + ["candidate"] * 2)
                    self.assertEqual([s["revision"] for s in spans], [r["base"]] * 2 + [r["candidate"]] * 2)
                    ids = [s["metrics"]["effect_id"] for s in spans]
                    self.assertTrue(effects.isdisjoint(ids))
                    effects.update(ids)
                    if mode == "group":
                        self.assertEqual(ids, [ids[0]] * 2 + [ids[2]] * 2)
                        self.assertNotEqual(ids[0], ids[2])
                    else:
                        self.assertEqual(len(set(ids)), 4)
                    counts = r["critical_path"]["guest_host_intervals"]
                    times = [s["metrics"]["guest"] for s in spans]
                    flags = [False, mode != "default", mode == "task", mode != "default"]
                    self.assertEqual([t.get("restarted", False) for t in times], flags)
                    self.assertEqual((counts["samples"], counts["restarts"]), (4, sum(flags)))
                    for t, s in zip(times, spans, strict=True):
                        self.assertGreater(t["engine_check_us"], 0)
                        self.assertFalse(s["metrics"]["truncated"])
                        total = sum(v or 0 for k, v in t.items() if k.endswith("_us"))
                        self.assertLessEqual(total, s["finish_us"] - s["start_us"])
                    for key in ("engine_check_us", "restart_check_us", "pack_us", "attach_us", "create_us"):
                        self.assertEqual(counts[key], sum(t.get(key) or 0 for t in times))
        for lang in ("python", "javascript"):
            good, bad = seen[lang, False], seen[lang, True]
            self.assertEqual(good[:3], bad[:3])
            self.assertNotEqual(good[3], bad[3])


if __name__ == "__main__":
    unittest.main()

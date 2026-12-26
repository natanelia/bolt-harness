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

    def test_complete_task_comparisons(self):
        # Keep the overlapped JavaScript series separate from the clean repeat.
        # All attempts must still be available for checking results.
        import random
        from compare import ARMS, CASES, summary

        builds = {}
        for arm, revision in zip(ARMS, ("17821ce", "00b09f3"), strict=True):
            header, row = map(json.loads, (ROOT / (revision + ".jsonl")).read_bytes().splitlines())
            self.assertTrue(header["checkpoint"] and header["revision"].startswith(revision))
            builds[arm] = row["sha256"]
        tasks, effects, identities, definitions = set(), set(), {}, {}
        for label, n in (("agent", 5), ("javascript", 3), ("javascript-overlap", 3), ("typescript", 3)):
            case = label.split("-")[0]
            with self.subTest(series=label):
                raw = (ROOT / (label + ".jsonl")).read_bytes().splitlines()
                head, *samples, last = map(json.loads, raw)
                self.assertEqual(head["schema"], "bolt.paired/1")
                self.assertEqual(head["binaries"], builds)
                signature = tuple(head[k] for k in ("benchmark_sha256", "fixture_sha256", "patch_sha256", "project"))
                self.assertEqual(signature, definitions.setdefault(case, signature))
                self.assertEqual((head["case"], head["pairs"], head["seed"]), (case, n, 5164))
                proof = ROOT.parents[1] / "release" / (CASES[case][-1] + ".jsonl")
                receipt = json.loads(proof.read_bytes().splitlines()[-1])["receipt"]
                checks = [receipt[k] for k in ("before", "after")]
                self.assertEqual(len(samples), 2 * (n + 1))
                self.assertEqual(last["summary"], summary(samples[2:]))
                order = [i % 2 for i in range(n)]
                random.Random(head["seed"]).shuffle(order)
                for i, first in enumerate([0] + order):
                    pair = samples[2*i:2*i+2]
                    for field in ("base", "revision", "patch", "observable", "inventory", "runner"):
                        self.assertEqual(pair[0][field], pair[1][field])
                    for position, arm in enumerate(ARMS[::-1] if first else ARMS):
                        row = pair[position]
                        self.assertEqual((row["pair"], row["position"], row["arm"]), (i, position, arm))
                        self.assertIs(row["warmup"], i == 0)
                        self.assertNotIn(row["task"], tasks)
                        tasks.add(row["task"])
                        self.assertEqual((row["status"], row["status_code"], row["reasons"]), ("verified", 0, []))
                        self.assertEqual(row["guest_profile"], "linux-amd64/qemu-checkpoint/1")
                        self.assertEqual((row["checks"], row["guest_attempts"], row["decisions"]),
                                         (2, 2, 3 if case == "agent" else 0))
                        self.assertEqual((row["base"], row["revision"], row["patch"]),
                                         (receipt["base"], receipt["candidate"], receipt["patch_digest"]))
                        key = (case, arm)
                        ids = tuple(row[k] for k in ("contract", "checker", "runner"))
                        self.assertEqual(ids, identities.setdefault(key, ids))
                        self.assertEqual(row["qemu_peak_kib"], max(s["metrics"]["qemu_rss_kib"] for s in row["spans"]))
                        self.assertEqual(row["observable"], [c["observed_digest"] for c in checks])
                        self.assertEqual(row["inventory"], [c["example"]["inventory"] for c in checks])
                        self.assertEqual(row["check_count"], [c["total"] for c in checks])
                        self.assertEqual((row["skips"], row["failures"]), ([0, 0], [[], []]))
                        self.assertTrue(0 < row["to_eligible_us"] <= row["controller_us"] <= row["process_us"])
                        self.assertGreater(row["pss_sample_kib"], 0)
                        self.assertEqual([s["operation"] for s in row["spans"]], ["baseline", "candidate"])
                        self.assertLessEqual(sum(s["duration_us"] for s in row["spans"]), row["controller_us"])
                        for s in row["spans"]:
                            m = s["metrics"]
                            self.assertNotIn(m["effect_id"], effects)
                            effects.add(m["effect_id"])
                            self.assertEqual((m["truncated"], m["command_exit"], m["driver_exit"]), (False, 0, 0))
                            self.assertTrue(0 < m["qemu_elapsed_us"] <= m["guest"]["attach_us"])
                            self.assertGreater(m["guest"]["engine_check_us"], 0)
                            self.assertLessEqual(sum(m["guest"].values()), s["duration_us"])


if __name__ == "__main__":
    unittest.main()

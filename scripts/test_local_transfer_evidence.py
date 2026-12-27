"""Join the fixed transfer arms without requiring the controller, model or Pi."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_pi_transfer as pi
import local_transfer as bolt
from compare import require
from test_local_transfer import ARCHIVE

# Pin complete captures, including the rows in which a tool could not run.
PINS = {
    "default": "995396830572308eba10e843ebb5efed2bea5addeaf26d2d3a4dd0792ac47551",
    "layout": "b26c7c23939c6a03d050bd98e260710f4ad2ef8fc7b67df2adf06ff8868cd0f9",
    "pi-inference": "fe92bc43fa0d600133e9ea2ac4d32b256ca05bb8245833c838e9b9a6ac46493f",
    "pi-scripted": "bce1b537ac1d5cd3c9958c6a0e22082f700b95cc7c96d9bfac09eb28bc619fe5",
    "pi-tokenize": "a22b6f3e3ea1b57b5510bbcb75c7a9b977a49454df8f149b8c68ee2a8b798106",
    "scripted": "55b1e155468a66e3309624d5efd68350ccd3e5e2de8151c762a82c31b3f18e0c",
    "search": "dcb4ff74920bb3984433591efba06410d15204882879e3c61c9b9b192c2263dd",
}


def joined(arms):
    """Check the original first controller prompt before adding any optional example."""
    ids, prompts, scores, totals = set(), {}, {}, {}
    for arm in bolt.ARMS:
        rows = arms[arm]
        require(len(rows) == len(bolt.TRIALS) and {(r["case"], r["task"]) for r in rows} == set(bolt.TRIALS),
                "Incomplete arm")
        scores[arm] = set()
        for row in rows:
            key = (row["case"], row["task"])
            prompt = row["actions"][0]["initial"]
            require(prompt == prompts.setdefault(key, prompt) and row["id"] not in ids, "Different input or reused task")
            ids.add(row["id"])
            if row["grade"]["delivered"]:
                scores[arm].add(key)
        first = Counter(r["actions"][0].get("op", "unreported") for r in rows)
        withheld = sum(a.get("op") == "run-withheld" for r in rows for a in r["actions"])
        require(all(bool(r["actions"][0]["extra"]) == (arm == "search") for r in rows), "Wrong intervention")
        totals[arm] = dict(bolt.summary(rows), first=dict(first), withheld=withheld,
                           missed_value_with_citation=sum(r["task"] == "ask" and r["grade"]["cited"]
                                                        and not r["grade"]["value"] for r in rows),
                           undelivered_exact_patches=sum(r["grade"]["exact_patch"] and not r["grade"]["delivered"]
                                                       for r in rows),
                           first_target_proposals=first["read-target"] + first["query-symbol"],
                           wrong_saves=sum(r["host_changes"] and not r["grade"]["delivered"] for r in rows))
    require(any(not r["grade"]["delivered"] and r["actions"][0].get("op") not in ("query-symbol", "read-target")
                for r in arms["layout"]), "No failed lookup to motivate a search example")
    totals["search_vs_layout"] = dict(gained=sorted(scores["search"]-scores["layout"]),
                                      lost=sorted(scores["layout"]-scores["search"]))
    return totals


def report():
    for arm, expected in PINS.items():
        require(bolt.lab.sha(ARCHIVE/(arm+".jsonl")) == expected, "Changed observation archive")
    bolt.audit(ARCHIVE/"scripted.jsonl", "scripted")
    for form in ("scripted", "tokenize"):
        pi.audit(ARCHIVE/("pi-"+form+".jsonl"), form)
    arms = {name: bolt.audit(ARCHIVE/(name+".jsonl"), name) for name in bolt.ARMS}
    stats = joined(arms)
    rows = pi.audit(ARCHIVE/"pi-inference.jsonl", "inference")
    turns = [t for r in rows for t in r["turns"]]
    measured = [t for t in turns if "input_tokens" in t and "output_tokens" in t]
    stats["pi_adapter"] = dict(
        attempts=len(rows), status=dict(Counter(r["status"] for r in rows)),
        exact_answers=sum(r["task"] == "ask" and r["grade"]["exact"] for r in rows),
        exact_edits=sum(r["task"] == "fix" and r["grade"]["exact"] for r in rows),
        withheld=dict(Counter(r["turns"][-1]["operation"] for r in rows if r["status"] == "outside_scope")),
        observed_requests=len(turns), reported_turns=len(measured),
        reported_input=sum(r["input_tokens"] for r in measured) if measured else None,
        reported_output=sum(r["output_tokens"] for r in measured) if measured else None,
        wall_us=sum(r["elapsed_us"] for r in rows))
    return stats


class Recorded(unittest.TestCase):
    def test_every_arm_including_failed_deliveries(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Report started a subprocess")):
            result = report()
        for arm in (*bolt.ARMS, "pi_adapter"):
            self.assertEqual(sum(result[arm]["status"].values()), len(bolt.TRIALS))

        self.assertEqual(result["search"]["undelivered_exact_patches"], 2)
        self.assertEqual(result["search"]["exact_saves"], 0)
        self.assertEqual(result["search_vs_layout"], dict(gained=[("typescript", "ask")], lost=[]))
        self.assertFalse(result["default"]["complete"] or result["layout"]["complete"])
        self.assertEqual(result["pi_adapter"]["withheld"], {"ls": 2, "read": 1, "edit": 2})

    def test_different_starting_evidence_or_duplicate_task_rejected(self):
        arms = {name: bolt.audit(ARCHIVE/(name+".jsonl"), name) for name in bolt.ARMS}
        for change in (lambda rows: rows["search"][0]["actions"][0].update(initial="0"*64),
                       lambda rows: rows["layout"][0].update(id=rows["default"][0]["id"]),
                       lambda rows: rows["default"].pop(),
                       lambda rows: rows["search"][0]["actions"][0].update(extra=0)):
            invalid = deepcopy(arms)
            change(invalid)
            with self.assertRaises(ValueError):
                joined(invalid)


if __name__ == "__main__":
    if sys.argv[1:] == ["--report"]:
        print(json.dumps(report(), indent=2, sort_keys=True))
    else:
        unittest.main()

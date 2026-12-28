"""Exercise replay with the two invented cases only. The holdout stays closed."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import study as run

DEV = HERE/"development.jsonl"


class Replay(unittest.TestCase):
    def setUp(self):
        self.suite, self.check = run.cases(True)
        self.schedule = run.order(self.suite)
        self.header, *self.rows, _ = map(json.loads, DEV.read_bytes().splitlines())

    def review(self, path):
        return run.audit(path, self.suite, self.check, self.schedule, run.heading(True,None), {})

    def corrupt(self, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"broken.jsonl"
            # Recompute the integrity digest. Reject the underlying contradiction.
            encoded = b"".join(map(run.wire, [self.header,*rows]))
            path.write_bytes(encoded + run.wire(dict(sha256=run.sha(encoded))))
            with self.assertRaises((run.limits.InvalidMethod,ValueError)):
                self.review(path)

    def test_actual_fixture(self):
        opens, scores = self.review(DEV)
        self.assertEqual(len(opens),6)
        self.assertEqual([scores[key]["correct"] for key in run.ARMS], [2,2,2])
        self.assertEqual([scores[key]["calls"] for key in run.ARMS], [5,3,3])
        self.assertNotEqual(opens["badge","marked"][1], opens["badge","lines"][1])

    def test_each_position_in_each_family(self):
        twelve = {str(i):dict(kind="read" if i%2 else "edit") for i in range(12)}
        schedule = run.order(twelve)
        self.assertEqual(len(schedule),36)
        for k in ("read","edit"):
            orders = [tuple(arm for _,arm in schedule[i:i+3]) for i in range(0,36,3)
                      if twelve[schedule[i][0]]["kind"] == k]
            self.assertEqual(sorted(orders), sorted(run.itertools.permutations(run.ARMS)))

    def test_missing_or_shifted_entries(self):
        self.corrupt(self.rows[:-1])
        self.corrupt(self.rows[::-1])
        rows = deepcopy(self.rows)
        rows[3]["task"] = rows[2]["task"]
        self.corrupt(rows)

    def test_stale_misplaced_and_unreported_answers(self):
        i = next(i for i,r in enumerate(self.rows) if r["id"]=="badge" and r["arm"]=="marked")
        case = run.task(self.suite["badge"],"marked")
        only_ink, = (k for k,t in run.references(case).items() if t[1:]==(1,1))
        for key, value in [("answer_sha","a"*64),("originals",False),("downgrade",False),("references",[]),
                           ("references",[only_ink]),("references",["0"*64])]:
            rows = deepcopy(self.rows)
            rows[i][key] = value
            self.corrupt(rows)
        rows = deepcopy(self.rows)
        rows[i]["usage"]["reported_turns"] = 0
        self.corrupt(rows)

    def test_private_evidence_including_closure(self):
        i = next(i for i,r in enumerate(self.rows) if r["id"]=="adjust" and r["arm"]=="lines")
        for key in ("patch","after"):
            rows = deepcopy(self.rows)
            rows[i]["private"][key] = "2"*64
            self.corrupt(rows)
        rows = deepcopy(self.rows)
        rows[i]["steps"][-1]["result"]["op"] = "discover"
        self.corrupt(rows)

    def test_keep_charge_and_input_boundaries(self):
        i = next(i for i,r in enumerate(self.rows) if r["arm"]=="lines")
        for key, value in [("expected","a"*64), ("usage",dict(input=1,output=0,ns=0,decoded="1"*64))]:
            rows = deepcopy(self.rows)
            rows[i]["steps"][0][key] = value
            self.corrupt(rows)
        rows = deepcopy(self.rows)
        rows[i]["steps"][0]["offered"]["lines"] = False
        self.corrupt(rows)

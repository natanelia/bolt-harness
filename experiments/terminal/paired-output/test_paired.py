"""Test paired replay with synthetic rows and no executable or signal."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paired as p


def observed(_binary, _tmp, row):
    i = row["pair"] * 2 + row["position"] + 1
    task, checksum = f"{i:032x}", f"{i:064x}"
    actions = ("start", "prepared", "delivery")
    base, control = p.base(), row["arm"] == "control"
    check = ("c" if control else "a") * 64
    elapsed = (170, 101, 106)[row["pair"]] if control else (1, 4, 10)[row["pair"]]
    common = dict(task=task, status="cancelled", exit=130)
    codes = ["partial", "cancelled"] if control else ["cancelled"]
    usage = dict.fromkeys(p.COUNTERS, 0)
    usage["decisions"] = 1
    row.update(terminal=False, capacity=4096, pending=4096, tail_bytes=4096,
               tail_sha256=sha256(p.prefix(task)).hexdigest(), stderr=0, exit=5 if control else 130,
               sent_ns=i * 1000, observed_ns=i * 1000 + elapsed, intact=True,
               plan=dict(task=task, base=base, checker=check, selection=p.SCOPE, host_apply=False),
               prompt=dict(turn=1, revision=base), journal=checksum, journal_after=checksum, review=common,
               receipt=dict(**common, base=base, schema="bolt.receipt/1", history="journal", provider="session",
                            scope=p.SCOPE, intent="ask", checker=check, host_changes=False, unresolved_effects=[],
                            candidate=None, answer="", references=[], reasons=codes, usage=usage),
               recovery=dict(schema="bolt.recovery/1", task=task, state="complete", recorded="cancelled",
                             watermark=3, through=3, more=False, revision=base, current=False, pending=None,
                             launcher=None, grants_restored=0, effects_replayed=0,
                             events=[dict(kind=k, sequence=n, revision=base) for n, k in enumerate(actions, 1)]))


class PairedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        self.path = work / "sample.jsonl"
        self.pins = {arm: work / arm for arm in p.ARMS}
        for arm, f in self.pins.items():
            f.write_text(arm)
        host = dict(os="Linux", machine="x86_64", kernel="test", cpu="fixture", affinity=[0, 1])
        with patch.object(p, "observe", side_effect=observed), patch.object(p, "host", return_value=host), \
                patch.object(p, "environment", side_effect=[dict(time_ns=n, memory_limit="1") for n in (1, 2)]):
            p.record(self.path, 2, self.pins)

    def test_statistics(self):
        result = p.audit(self.path, self.pins)
        self.assertEqual(result["warmup"]["control"]["wait_ns"]["p50"], 170)
        self.assertEqual(result["measured"]["control"]["exits"], {"5": 2})
        self.assertEqual(result["measured"]["control"]["wrong_exits"], 2)
        self.assertEqual(result["measured"]["candidate"]["wait_ns"], dict(n=2, p50=4, p95=10))
        self.assertEqual(result["measured"]["candidate_minus_control_ns"], dict(n=2, p50=-97, p95=-96))
        order = list(p.schedule(100))
        self.assertEqual([sum(x["position"] == 0 and x["arm"] == arm for x in order[2:])
                          for arm in p.ARMS], [50, 50])

    def test_changed_control_and_torn_log(self):
        self.pins["control"].write_text("other")
        with self.assertRaises(ValueError):
            p.audit(self.path, self.pins)
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            p.audit(self.path)

    def test_semantics_even_with_resealed_log(self):
        raw = self.path.read_bytes()
        for chain in ("terminal", "pending", "tail_sha256", "plan.base", "receipt.references",
                      "receipt.status", "receipt.usage.decisions", "recovery.current", "recovery.events",
                      "journal_after", "intact", "position", "observed_ns"):
            rows = [json.loads(line) for line in raw.splitlines()]
            target = rows[4]
            keys = chain.split(".")
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = chain != 'intact'
            body = b"".join(map(p.encode, rows[:-1]))
            rows[-1]["records_sha256"] = sha256(body).hexdigest()
            self.path.write_bytes(body + p.encode(rows[-1]))
            with self.subTest(change=chain), self.assertRaises(ValueError):
                p.audit(self.path)


if __name__ == "__main__":
    unittest.main()

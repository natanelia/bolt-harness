"""Synthetic controls for paired search accounting. Never invoke an app."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fresh as study


def synthetic():
    rows = [dict(rounds=1, revision="0" * 64, tree="a" * 64)]
    for i, order in enumerate(study.lab.cli.orders(list(study.ARMS), 1)):
        records = {}
        for name in order:
            _, readers = study.ARMS[name]
            sample = dict.fromkeys(study.DIAGNOSTIC, 0)
            sample.update(wall_ns=100 if not i else (6 if name == "compact" else 12), cpu_us=4, maxrss_kib=3)
            if readers is not None:
                sample.update(revision=rows[0]["revision"], observed_us=7, recheck_us=2)
                if readers:
                    sample.update(dispatch=study.bench.counters(8192, readers))
            records[name] = sample
        rows.append(dict(index=i, order=order, samples=records))
    rows.append(dict(tree=rows[0]["tree"], after={}, checks=dict.fromkeys(study.CONFIG, study.bench.CHECKS)))
    return rows


def encode(rows):
    body = b"".join(map(study.wire, rows))
    return body + study.wire(dict(sha256=sha256(body).hexdigest()))


class Fresh(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(study, "plan", return_value=None))

    def test_paired_reports_skip_warmup(self):
        data = study.report(study.audit(BytesIO(encode(synthetic()))))
        self.assertEqual(data["ordinary"]["wall_ns"], {"n": 1, "p50": 12, "p95": 12})
        self.assertEqual(data["compact"]["release"], {"wins": 1, "p50": 0.5})
        self.assertEqual(data["release"]["rg4"], {"wins": 0, "p50": 1})

    def test_cannot_relabel_or_hide_missing_second_pass(self):
        for change in (dict(dispatch=dict(readers=2, observed_files=8192, rechecked_files=8192)),
                       dict(dispatch=dict(readers=3, observed_files=8192, rechecked_files=0)),
                       dict(revision="1" * 64), dict(recheck_us=0), dict(wall_ns=True),
                       dict(maxrss_kib=-1), dict(cpu_us=0), dict(unexpected=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rows = synthetic()
                rows[2]["samples"]["compact"].update(change)
                study.audit(BytesIO(encode(rows)))

    def test_cannot_reorder_or_remove_failures(self):
        original = synthetic()
        for kind in ("order", "sample", "cpu", "unrestored", "edge", "extra", "digest"):
            rows = deepcopy(original)
            if kind == "order":
                rows[1]["order"].reverse()
            elif kind == "sample":
                del rows[2]["samples"]["rg4"]
            elif kind == "cpu":
                rows[1]["samples"]["rg4"]["cpu_us"] = 0
            elif kind == "unrestored":
                rows[-1]["tree"] = "b" * 64
            elif kind == "edge":
                rows[-1]["checks"]["pair"] = {}
            body = encode(rows)
            if kind == "extra":
                body += b"\n"
            if kind == "digest":
                body = body.replace(b'"cpu_us":4', b'"cpu_us":3')
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                study.audit(BytesIO(body))


if __name__ == "__main__":
    unittest.main()

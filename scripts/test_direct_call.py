"""Offline controls for the two ways to invoke the reviewed extension."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import bench_direct_call as bench


def signed(body):
    return {**body, "digest": bench.sha(bench.encode(body))}


def example():
    plan = bench.plan(bench.fixtures(), 100)
    host = dict(system="Linux", machine="x86_64", kernel="test", python="3.11", cpus=1, load=[0.0] * 3)
    rows = []
    for i, arm in bench.schedule(100):
        ns = i + (3 if arm == "wrapper" else 0) if i else 10**9
        raw = bench.encode(plan["events"][arm]) + b"\n"
        rows.append(dict(pair=i, arm=arm, wall_ns=ns, stdout_sha256=bench.sha(raw)))
    return dict(plan=plan, host=host, samples=rows, summary=bench.summary(rows))


class DirectCallTests(unittest.TestCase):
    def test_balance_and_warmup_exclusion(self):
        body = example()
        result = bench.validate(signed(body))
        self.assertEqual(result["wall_ns"]["direct"], dict(n=100, p50=50, p95=95))
        self.assertEqual(result["wall_ns"]["wrapper"], dict(n=100, p50=53, p95=98))
        self.assertEqual(result["paired_wrapper_minus_direct_ns"], dict(n=100, p50=3, p95=3))
        self.assertEqual(result["direct_faster"], 100)
        rows = body["samples"][2:]
        self.assertEqual(sum(r["arm"] == "wrapper" for r in rows[::2]), 50)
        for count in (0, 1, 99, 102, True, 2.0):
            with self.assertRaises(ValueError):
                list(bench.schedule(count))

    def test_exact_answer_and_type_checks(self):
        events = bench.expected(bench.fixtures())
        direct, wrapped = events["direct"]["result"], events["wrapper"]["result"]
        self.assertEqual([direct["calls"], wrapped["calls"]], [2, 3])
        self.assertEqual(direct["value"], wrapped["value"])
        self.assertEqual(direct["value"]["text"], "def invoice_total(items, voucher_cents):\n")
        self.assertEqual(direct["revision"], wrapped["revision"])
        self.assertEqual(direct["revision"], "c3c93959d31b7cafcafe7e11c37e8283d29d31e0e35344bb5a1a7aac4c3211e7")
        wanted = events["direct"]
        raw = bench.encode(wanted) + b"\n"
        self.assertEqual(bench.observation(raw, wanted), bench.sha(raw))
        for altered in (raw[:-1], raw + raw, raw.replace(b'"seq":1', b'"seq":1,"seq":1'),
                        raw.replace(b'"exit":0', b'"exit":false'), raw.replace(b"true", b"1"),
                        raw.replace(b'"calls":2', b'"calls":3'), raw.replace(b"items", b"item"),
                        raw.replace(b'"start":4', b'"start":4.0'), bench.encode(events["wrapper"]) + b"\n"):
            with self.assertRaises(ValueError):
                bench.observation(altered, wanted)

    def test_recomputed_checksum_does_not_override_oracle(self):
        base = example()
        for modify in (
            lambda r: r["samples"].pop(),
            lambda r: r["samples"].reverse(),
            lambda r: r["samples"][0].update(stdout_sha256="0" * 64),
            lambda r: r["samples"][3].update(pair=True),
            lambda r: r["samples"][6].update(wall_ns=True),
            lambda r: r["samples"][4].update(wall_ns=0),
            lambda r: r["summary"]["wall_ns"]["direct"].update(p95=90),
            lambda r: r["plan"]["argv"]["direct"].append("--program"),
            lambda r: r["plan"]["events"]["wrapper"]["result"].update(calls=2),
            lambda r: r["plan"]["binary"].update(sha256="0" * 64),
            lambda r: r["plan"]["inputs"].update({bench.PACK: "0" * 64}),
            lambda r: r["plan"].update(script="0" * 64),
        ):
            body = deepcopy(base)
            modify(body)
            with self.assertRaises(ValueError):
                bench.validate(signed(body))

    def test_offline_report_boundaries(self):
        body = example()
        raw = bench.encode(signed(body)) + b"\n"
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "record"
            report.write_bytes(raw)
            self.assertEqual(bench.audit(report), body["summary"])
            with self.assertRaises(ValueError):
                bench.audit(report, pairs=2)
            for altered in (raw[:-1], raw + raw, raw.replace(b'"wall_ns":1}', b'"wall_ns":2}'),
                            b" " * 131073):
                report.write_bytes(altered)
                with self.assertRaises(ValueError):
                    bench.audit(report)


if __name__ == "__main__":
    unittest.main()

"""Check the startup auditor with synthetic counters and deliberately invalid pairs."""
from copy import deepcopy
from hashlib import sha256
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_local_chat as lab


def rows():
    records = [dict(schema=lab.SCHEMA, drivers=lab.files(), model=lab.setup.MODEL, arch="x86_64",
                    control=lab.CONTROL, launcher=lab.STARTER, options=lab.OPTIONS.copy(), prepare_ns=1280000, seed=483, cpus=[4],
                    cpu="Generated", rounds=3, model_bytes=1200000000)]
    for i, order in lab.schedule(3, 483):
        arms = {}
        for key in order:
            direct = key == "direct"
            arms[key] = dict(ns=(200 if direct else 20) * (100 if not i else i) * 1000000, screen="d"*64,
                             app=dict(pss_kib=1500, rss_kib=1900, rchar=1200000123 if direct else 3750, swap_kib=0),
                             peer=dict(pss_kib=9800 if direct else 620, rss_kib=12000, rchar=64238, swap_kib=0))
        records.append(dict(pair=i, order=order, results=arms))
    return [*records, dict(after={})]


def seal(data):
    raw = b"".join(map(lab.encode, data))
    return raw + lab.encode(dict(digest=sha256(raw).hexdigest()))


class PromptFamily(unittest.TestCase):
    def setUp(self):
        self.proc = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.link(20, 10)
        self.link(30, 20)

    def link(self, pid, parent):
        task = self.proc / str(pid)
        task.mkdir(exist_ok=True)
        (task / "status").write_text(f"Pid:\t{pid}\nPPid:\t{parent}\n")

    def test_no_thread_children_file_or_unrelated_process_required(self):
        self.link(50, 1)
        (self.proc / "60").mkdir()
        lab.check_family(10, 20, 30, self.proc)

    def test_count_extra_workers_reparenting_and_lost_counters(self):
        for parent in (10, 20, 30):
            self.link(40, parent)
            with self.subTest(parent=parent), self.assertRaises(ValueError):
                lab.check_family(10, 20, 30, self.proc)
        self.link(40, 1)
        self.link(30, 10)
        with self.assertRaises(ValueError):
            lab.check_family(10, 20, 30, self.proc)
        (self.proc / "30/status").write_text("Pid:\t30\n")
        with self.assertRaisesRegex(ValueError, "Missing parent"):
            lab.check_family(10, 20, 30, self.proc)


class Launch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.observed = rows()

    def test_every_pair_counts_and_setup_stays_separate(self):
        report = lab.summary(*lab.audit(io.BytesIO(seal(self.observed))))
        self.assertEqual(report["one_time_profile_ms"], 1.28)
        self.assertEqual(report["faster"], 3)
        self.assertEqual(report["lower_pss"], 3)
        self.assertEqual(report["direct"]["prompt_ms"], dict(n=3, p50=400, p95=600))
        self.assertEqual(report["deferred"]["prompt_ms"], dict(n=3, p50=40, p95=60))
        self.assertEqual(report["deferred"]["both_kib"]["p50"], 2120)
        self.assertEqual(report["direct"]["both_kib"]["p95"], 11300)

    def test_identity_order_and_screen(self):
        for path, value in (([0, "control"], "f"*64), ([0, "model"], "b"*64), ([0, "drivers"], {}),
                            ([0, "launcher"], "d"*64), ([0, "options", "guided"], True),
                            ([0, "rounds"], 2), ([1, "order"], ["direct"] * 2), ([2, "pair"], True),
                            ([3, "results", "deferred", "screen"], "a"*64), ([2, "results", "direct", "ns"], 0)):
            data = deepcopy(self.observed)
            obj = data
            for node in path[:-1]:
                obj = obj[node]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.audit(io.BytesIO(seal(data)))

    def test_archive_is_exact_and_cannot_stand_in_for_a_fresh_launch(self):
        with (lab.ROOT / "evidence/development/local-open/launch.jsonl").open("rb") as old:
            header, data = lab.audit(old)
        self.assertEqual(len(data), 100)
        self.assertNotEqual(header["schema"], lab.SCHEMA)
        self.assertNotEqual(header["control"], lab.CONTROL)
        rows = deepcopy(self.observed)
        rows[0]["schema"] = header["schema"]
        with self.assertRaisesRegex(ValueError, "historical"):
            lab.audit(io.BytesIO(seal(rows)))

    def test_read_or_memory_missing(self):
        for arm, domain, field, value in (("direct", "app", "rchar", 1234),
                                          ("deferred", "peer", "rchar", 1200000000),
                                          ("direct", "app", "swap_kib", 1),
                                          ("direct", "peer", "pss_kib", 0),
                                          ("deferred", "app", "rss_kib", 1499)):
            data = deepcopy(self.observed)
            data[4]["results"][arm][domain][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.audit(io.BytesIO(seal(data)))

    def test_missing_or_noncanonical_bytes(self):
        raw = seal(self.observed)
        for data in (raw[:-1], raw+b"\n", raw.replace(b"9800", b"9900", 1), b" " + raw,
                     seal(self.observed[:-1]), seal(self.observed+[{}])):
            with self.assertRaises(ValueError):
                lab.audit(io.BytesIO(data))


if __name__ == "__main__":
    unittest.main()

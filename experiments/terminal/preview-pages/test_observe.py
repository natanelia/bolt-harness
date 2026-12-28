"""Raw page accounting and negative controls. No controller executions."""
from copy import deepcopy
import json
import unittest

import observe as o


class Attribution(unittest.TestCase):
    def test_half_open_intervals_shared_last_page_and_unmapped_gaps(self):
        p = o.PAGE
        meta = dict(size=7*p, start=p, end=6*p+1, shared_last=True,
                    sections={"a": [p, p+1], "b": [p+1, 2*p], "c": [4*p, 6*p+1]})
        o.check_layout(meta)
        runs = o.intervals({5, 1, 0, 3})
        self.assertEqual(runs, [[0, 2], [3, 4], [5, 6]])
        self.assertEqual(o.explain(meta, runs, 14), dict(boundary=4, padding=4, c=6))
        self.assertEqual(o.explain(meta, [[3, 5]], 8), dict(c=8))
        with self.assertRaises(ValueError):
            o.explain(meta, runs, 16)

    def test_rejects_misplaced_sections_or_double_counting(self):
        data = json.loads(o.HERE.with_name("observed.json").read_bytes())
        meta = data["layouts"]["trial"]
        for begin in (meta["start"] - 1, meta["start"], meta["end"]):
            bad = deepcopy(meta)
            bad["sections"]["extra"] = [begin, begin+1]
            with self.assertRaises(ValueError):
                o.check_layout(bad)
        for runs in ([], [[0, 1], [1, 2]], [[0, 2], [1, 2]], [[1, 2], [0, 1]], [[0, 0]],
                     [[True, 3]], [[-1, 1]], [[0, o.pages(meta)+1]]):
            with self.subTest(runs=runs), self.assertRaises(ValueError):
                o.explain(meta, runs, 8)

    def test_replay_all_forms_rejects_unpaired_or_stale_data(self):
        raw = json.loads(o.HERE.with_name("observed.json").read_bytes())
        results = o.audit(raw, o.PINS)
        for arm, expected in (("control", 450), ("trial", 1134)):
            prompt = results[arm+"-prompt"]
            self.assertTrue(all(len(v) == 1 for v in prompt.values()))
            self.assertEqual(sum(v[0] for v in prompt.values()), expected)
        for change in (lambda d: d["rows"].pop(),
                       lambda d: d["rows"].reverse(),
                       lambda d: d["binaries"].update(trial="1" * 64),
                       lambda d: d["rows"][0].update(text=8),
                       lambda d: d["rows"][0].update(Pss_File=1),
                       lambda d: d["layouts"]["control"].update(shared_last=1)):
            bad = deepcopy(raw)
            change(bad)
            with self.assertRaises(ValueError):
                o.audit(bad, o.PINS)


if __name__ == "__main__":
    unittest.main()

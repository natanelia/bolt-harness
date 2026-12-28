import unittest
import report


class PairedSummary(unittest.TestCase):
    def test_archive(self):
        rows = report.archive()
        self.assertEqual(set(rows), {"bh", "tui", "chat"})
        for form in rows.values():
            self.assertEqual(form["Pss"]["control"]["n"], 100)
            self.assertEqual(form["Pss"]["trial"]["n"], 100)
            self.assertEqual(form["elapsed_ns"]["trial"]["n"], 100)
            self.assertEqual(form["Pss"]["wins"], 100)
        with self.assertRaises(ValueError):
            report.study(digest=report.pair.CONTROL)

    def test_reader(self):
        rows = report.archive(reader=True)
        for form in rows.values():
            self.assertEqual(form["preview"]["trial"]["n"], 300)
            self.assertEqual(form["elapsed_ns"]["control"]["n"], 300)
            self.assertEqual(form["preview"]["wins"], 300)
        with self.assertRaises(ValueError):
            report.study(name="reader", digest=report.PACKED)

    def test_join_by_cycle(self):
        rows = {("bh", "control"): [dict(cycle=2, x=30), dict(cycle=1, x=10)],
                ("bh", "trial"): [dict(cycle=1, x=10), dict(cycle=2, x=15)]}
        result = report.measure(rows, "bh", "x")
        self.assertEqual((result["wins"], result["ties"]), (1, 1))
        self.assertEqual(result["paired_ratio"]["p50"], .5)
        for cycle in (1, 3):
            rows["bh", "trial"][1]["cycle"] = cycle
            with self.assertRaises(ValueError):
                report.measure(rows, "bh", "x")

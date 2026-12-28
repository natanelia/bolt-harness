import unittest

from profile_scan import KEYS, pair_ms, plan, valid_sample


class Timers(unittest.TestCase):
    def setUp(self):
        self.events = [[False, 25, [2]*len(KEYS)], [True, 24, [2]*len(KEYS)]]
        self.events[1][2][4:6] = [0, 0]

    def test_two_distinct_passes(self):
        valid_sample([], False)
        valid_sample(self.events, True)
        for wrong in [[], self.events[:1], self.events[::-1], self.events * 2]:
            with self.assertRaises(ValueError):
                valid_sample(wrong, True)
        with self.assertRaises(ValueError):
            valid_sample(self.events, False)

    def test_do_not_attribute_overlap(self):
        self.events[0][2][0] = 8
        with self.assertRaises(ValueError):
            valid_sample(self.events, True)

    def test_verification_reopens_every_file_but_does_not_match(self):
        for phase in [0, 2, 3, 5, 6, 7]:
            row = self.events[1][2]
            saved = row[phase]
            row[phase] = 1 if saved == 0 else 0
            with self.assertRaises(ValueError):
                valid_sample(self.events, True)
            row[phase] = saved

    def test_quantiles_and_warmup(self):
        self.assertEqual(pair_ms(i * 1000000 for i in range(100, 0, -1)), [50.5, 95])
        arms = list(plan(100))
        self.assertEqual(len(set(arms)), 404)
        self.assertEqual(sum(t == 0 for _, t, _ in arms), 4)
        self.assertEqual(arms, list(plan(100)))


if __name__ == "__main__":
    unittest.main()

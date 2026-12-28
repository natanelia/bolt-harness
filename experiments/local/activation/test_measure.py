from collections import Counter
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure as m


class Controls(unittest.TestCase):
    def test_rotations(self):
        for mode in ("activation", "confirm", "batch"):
            order = list(m.schedule(6, mode, m.SEED))
            self.assertEqual([i for i,_ in order], list(range(7)))
            for position in range(len(order[0][1])):
                counts = Counter(seq[position] for _, seq in order[1:])
                self.assertEqual(set(counts), set(m.arms(mode)))
                self.assertEqual(len(set(counts.values())), 1)

    def test_activation_bytes_and_request_counts(self):
        n = 1117320768
        start = dict(VmSize=4096, VmRSS=512, VmHWM=512, VmSwap=0, VmData=200, RssFile=446, RssAnon=66,
                     RssShmem=0, rchar=10)
        done = dict(start, rchar=n+10)
        header = dict(model_bytes=n, controller=None)
        r = dict(load_ns=1000, calls=[], before=start, ready=done, final=done)
        self.assertEqual(m.verify_trial(r, "mapped", header)["read_bytes"], n)
        with self.assertRaisesRegex(ValueError, "Unexpected model input"):
            m.verify_trial(r, "released", header)
        with self.assertRaisesRegex(ValueError, "Missing decision"):
            m.verify_trial(r, "single", dict(header, controller="app"))
        with self.assertRaisesRegex(ValueError, "Invalid memory"):
            m.verify_trial(dict(r, final=dict(done, VmSize=5*1024**2)), "mapped", header)

    def test_token_counts(self):
        n = 1117320768
        entry = dict(VmSize=4096, VmRSS=512, VmHWM=512, VmSwap=0, VmData=200, RssFile=446, RssAnon=66,
                     RssShmem=0, rchar=10)
        finish = dict(entry, rchar=2*n+10)
        call = dict(ns=2000, input=100, output=50, action_sha="a"*64, action="inspect")
        row = dict(before=entry, ready=finish, final=finish, load_ns=2000, calls=[call]*2)
        header = dict(model_bytes=n, controller="test")
        self.assertEqual(m.verify_trial(row, "released", header)["first_ms"], 0.004)
        for changes in (dict(output=0), dict(input=16350), dict(ns=-1), dict(action_sha="a")):
            with self.assertRaisesRegex(ValueError, "Missing output"):
                m.verify_trial(dict(row,calls=[call, dict(call,**changes)]), "released", header)


if __name__ == "__main__":
    unittest.main()

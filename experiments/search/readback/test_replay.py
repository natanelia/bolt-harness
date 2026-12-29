"""Exercise the replay checks even if a modified record has a new trailer checksum."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare_readback as checked
import navigation as live


def modified(data, arm, change):
    head, *rows, last = map(json.loads, data.splitlines())
    change(next(r for r in rows if r["trial"] == 1 and r["arm"] == arm))
    body = b"".join(checked.lab.wire(r) for r in [head, *rows])
    last["digest" if "digest" in last else "hash"] = hashlib.sha256(body).hexdigest()
    return body + checked.lab.wire(last)


class Reports(unittest.TestCase):
    def test_first_and_follow_up(self):
        for path in ("checked.jsonl", "final.jsonl"):
            data = (HERE/path).read_bytes()
            result = checked.report(data)
            self.assertEqual(result["rounds"], 100)
            with self.assertRaises(ValueError):
                checked.report(data[:-1])
        for field, value in (("reads",checked.BYTES), ("trial",0), ("output","0"*64)):
            with self.assertRaises(ValueError):
                checked.report(modified(data,"after",lambda row:row.update({field:value})))
        with self.assertRaises(ValueError):
            checked.report(modified(data,"after",lambda row:row["next"].update(reads=0)))

    def test_no_unchecked_or_incomplete_record(self):
        path = HERE/"navigation.jsonl"
        self.assertEqual(set(live.KEYS), set(live.audit(path)))
        data = path.read_bytes()
        for arm, key, value in (("checked","reads",checked.BYTES),("live","reads",0),
                                ("cli_checked","verify_us",0),("rg","output","0"*64)):
            with tempfile.TemporaryDirectory() as td:
                bad = Path(td)/"bad.jsonl"
                bad.write_bytes(modified(data,arm,lambda r:r.update({key:value})))
                with self.assertRaises(ValueError):
                    live.audit(bad)


if __name__ == "__main__":
    unittest.main()

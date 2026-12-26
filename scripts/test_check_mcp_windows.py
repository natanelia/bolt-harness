"""Validate portable control records on any host, with no Wine launch."""
import json
import unittest

import check_mcp_windows as check


class WindowsClient(unittest.TestCase):
    def setUp(self):
        self.selection = (check.ROOT / "integrations/addons/handbook.json").read_bytes()
        self.profile = "windows-x86_64"
        binding = dict(name="handbook", principal="demo", tool="handbook.lookup",
                       id="498e9bf13562ef41d4c5cd205f803db73048feb095f4f6f001fc2ab13bfa55cc",
                       arguments_id="487baba5ad208861ca4693d598fe095e0272f9155d6a7ee93fca541fc60a14a2",
                       inventory="bc9cdde7c03fba856c091bb52f761cc634dbad0df1b118a7ceb67aa12e9547e5")
        event = dict(schema="bolt.event/1", event="terminal", seq=1)
        answered = dict(**event, status="answered", exit=0)
        host = dict(host="windows-x86_64", inference=False, mcp_stdio=True)
        self.rows = [dict(**answered, result=host),
                     dict(**answered, result=dict(addons=dict(skills=[], mcp=binding)))]
        self.rows += [dict(**event, status="blocked", exit=2, reason=reason)
                      for reason in [check.UNAVAILABLE]*3 + [check.UNSELECTED]]

    def lines(self):
        return [json.dumps(row).encode() for row in self.rows]

    def test_preview_does_not_authorize_a_client(self):
        check.validate(self.profile, self.selection, self.lines())
        self.rows[0]["result"]["host"] = "windows-aarch64"
        check.validate("windows-arm64", self.selection, self.lines())
        with self.assertRaisesRegex(ValueError, "Wrong host"):
            check.validate(self.profile, self.selection, self.lines())

    def test_full_record_and_exact_failure_required(self):
        lines = self.lines()
        for bad in (lines[:-1], lines + lines[-1:], lines[:2]+lines[3:]+lines[2:3]):
            with self.assertRaises(ValueError):
                check.validate(self.profile, self.selection, bad)
        for i, change in ((0, dict(exit=False)), (1, dict(seq=True)),
                          (2, dict(exit=0)), (3, dict(reason=check.UNSELECTED)),
                          (4, dict(status="answered")), (5, dict(result={}))):
            with self.subTest(i=i), self.assertRaises(ValueError):
                bad = lines[:]
                bad[i] = json.dumps(dict(self.rows[i], **change)).encode()
                check.validate(self.profile, self.selection, bad)

    def test_selection_and_arguments_must_be_exact(self):
        with self.assertRaisesRegex(ValueError, "binding"):
            check.validate(self.profile, self.selection + b" ", self.lines())
        self.rows[1]["result"]["addons"]["mcp"]["arguments_id"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "binding"):
            check.validate(self.profile, self.selection, self.lines())

    def test_duplicate_field(self):
        lines = self.lines()
        lines[4] = b'{"status": "answered", ' + lines[4][1:]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            check.validate(self.profile, self.selection, lines)


if __name__ == "__main__":
    unittest.main()

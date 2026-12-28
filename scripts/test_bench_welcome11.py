"""Check prompt evidence and reject drift without starting terminals."""
import io
import unittest

import bench_welcome10 as old
import bench_welcome11 as new


class PromptProtocol(unittest.TestCase):
    def test_complete_frame_is_required_and_controls_remain_unchanged(self):
        revision = "b" * 64
        control = old.expected(revision, old.VERSION)
        for arm, release in new.RELEASES.items():
            greeting, grant, result = new.expected(revision, release)
            self.assertEqual((grant, result), control[1:])
            self.assertEqual(greeting, control[0].replace(old.VERSION.encode(), release.encode()))
            self.assertEqual(new.check_start(greeting, revision), (release, (greeting, grant, result)))
            with self.assertRaises(ValueError):
                new.check_start(greeting[:-1], revision)
            with self.assertRaises(ValueError):
                new.check({"arm": arm, "release": next(v for v in new.RELEASES.values() if v != release)})
        self.assertEqual(control, old.expected(revision, old.VERSION))
        self.assertNotEqual(new._driver, old._driver)

    def test_binaries_bound_to_launch_order_and_driver(self):
        for schema in (new.SCHEMA, new.CONTINUOUS):
            head = dict(schema=schema, script=old.DRIVER_SHA, binaries=new.BINARIES)
            data = io.BytesIO()
            new.record(data, head)
            data.seek(0)
            row = new.take(data)
            self.assertEqual(row, dict(new.PROTOCOL, schema=schema))
            for key in ("terminal", "driver", "editor", "script"):
                with self.assertRaises(ValueError):
                    new.check({**row, key: "f" * 64})
            with self.assertRaises(ValueError):
                new.record(io.BytesIO(), dict(head, binaries=dict(new.BINARIES, trial=old.DRIVER_SHA)))
            with self.assertRaises(ValueError):
                old.check(row, replay=True)


if __name__ == "__main__":
    unittest.main()

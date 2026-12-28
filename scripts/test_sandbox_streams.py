"""Boundary tests for the independent Sandboxed script-output observer."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_sandbox_streams as driver


def context(case):
    return dict(permissions=dict(sandboxed=True, private_edits=True, project_edits=False, host_commands=False),
                project="/project", goal=case.goal,
                recent=[dict(op="inspect", result=dict(copy="folder1/" + case.name, text=case.program))])


class Streams(unittest.TestCase):
    def test_only_opened_sibling_can_run(self):
        probe = driver.CASES[0]
        for key in ("sandboxed", "private_edits", "project_edits", "host_commands"):
            data = context(probe)
            data["permissions"][key] = not data["permissions"][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                driver.decide(data, Path("/"))
        for key in ("copy", "text"):
            data = context(probe)
            data["recent"][0]["result"][key] += ".changed"
            with self.subTest(key=key), self.assertRaises(ValueError):
                driver.decide(data, Path("/"))

    def test_lengths_are_bytes_and_limits_apply_to_independent_pipes(self):
        self.assertEqual([(p.name, len(p.out), len(p.err)) for p in driver.CASES if p.over],
                         [("extra.py", 6, 4097), ("extra.ts", 4097, 0)])
        self.assertEqual([p.name for p in driver.CASES if p.withheld], ["binary.py", "control.ts", "marker.py"])
        self.assertEqual([p.name for p in driver.CASES if len(p.out) == driver.LIMIT],
                         ["pair.py", "accent.mjs", "split.py"])
        for p in driver.CASES:
            model = context(p)
            expected = dict(op="run", name="sandbox", cwd="../other",
                            argv=["python3" if p.name.endswith(".py") else "node", p.name])
            self.assertEqual(driver.decide(model, Path("/")), expected)
            if p.over:
                model["recent"].append(dict(op="run", result={"stdout": "partial"}))
                with self.subTest(probe=p.name), self.assertRaises(ValueError):
                    driver.decide(model, Path("/"))
                continue
            view = p.observation()
            model["recent"].append(dict(op="run", result=view))
            self.assertEqual(driver.decide(model, Path("/"))["op"], "finish")
            if p.withheld:
                self.assertEqual(view["stdout"] + view["stderr"], "")
            else:
                self.assertEqual((view["stdout"].encode(), view["stderr"].encode()), (p.out, p.err))

    def test_reject_truncated_bytes_wrong_types_or_a_false_green(self):
        p = driver.CASES[0]
        view = p.observation()
        self.assertEqual(len(view["stdout"]), 4096)
        self.assertEqual(len(view["stderr"]), 4096)
        for key, change in (("stdout", view["stdout"][:-1]), ("stderr", view["stderr"][:-1]),
                            ("code", 0), ("verified", True), ("verified", 0), ("sandboxed", False)):
            model = context(p)
            model["recent"].append(dict(op="run", result={**view, key: change}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                driver.decide(model, Path("/"))

    def test_malformed_stream_suppresses_both(self):
        for p in driver.CASES:
            if p.withheld:
                for stream in ("stdout", "stderr"):
                    model = context(p)
                    model["recent"].append(dict(op="run", result={**p.observation(), stream: "public"}))
                    with self.subTest(probe=p.name, stream=stream), self.assertRaises(ValueError):
                        driver.decide(model, Path("/"))


if __name__ == "__main__":
    unittest.main()

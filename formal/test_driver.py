"""Controllable cases exercise the formal driver's queue without a checker dependency."""
from argparse import Namespace
import contextlib
import io
from pathlib import Path
from queue import Queue
import threading
import unittest
from unittest.mock import patch

import check


class Driver(unittest.TestCase):
    def test_only_the_caller_collects_results_and_backlog_is_bounded(self):
        owner = threading.get_ident()
        for jobs in (1, 2, 4):
            issued = 0
            seen = set()
            started = threading.Barrier(jobs)

            def run(i):
                if i < jobs:
                    started.wait(timeout=8)
                return i

            def collect(x):
                self.assertEqual(threading.get_ident(), owner)
                self.assertNotIn(x, seen)
                seen.add(x)

            def cases():
                nonlocal issued
                for index in range(37):
                    issued += 1
                    self.assertLessEqual(issued - len(seen), jobs)
                    yield (lambda item=index: run(item)), collect

            check.schedule(cases(), jobs)
            self.assertEqual(seen, set(range(37)))
            check.schedule([], jobs)

    def test_on_failure_do_not_launch_the_tail(self):
        for jobs in (1, 3):
            ended = Queue()
            entered = threading.Barrier(jobs)
            release = threading.Event()
            def run(i):
                entered.wait(timeout=8)
                if i:
                    self.assertTrue(release.wait(timeout=8))
                ended.put(i)
                return i

            def finish(i):
                self.assertEqual(i, 0)
                release.set()
                raise ValueError("probe failed")

            def cases():
                for i in range(jobs):
                    yield (lambda n=i: run(n)), finish
                self.fail("scheduled another case after a known failure")

            with self.assertRaisesRegex(ValueError, "probe failed"):
                check.schedule(cases(), jobs)
            self.assertEqual(ended.qsize(), jobs)

    def test_serial_and_parallel_suites_include_the_same_cases(self):
        def fake_run(command, model, source, config, violation=None, trace=None):
            if violation:
                return {"violated": violation, "steps": 1}
            return (7, 5, 3) if model == "AgentReplay" else check.COVERAGE[model]

        for quick in (False, True):
            args = Namespace(model=None, quick=quick, tlc_jar=Path("ignored"), tier1=True)
            reports = []
            for jobs in (1, 3):
                engines = [("tla-ts", ["node"], "x"), ("tlc", ["java"], "y")]
                output = {}
                with patch.object(check, "engines", return_value=engines), \
                     patch.object(check, "run", side_effect=fake_run), \
                     contextlib.redirect_stdout(io.StringIO()):
                    check.schedule(check.suite(args, output), jobs)
                self.assertEqual(engines[0][1], ["node"])
                self.assertIn("-XX:TieredStopAtLevel=1", engines[1][1])
                for entry in output.values():
                    self.assertEqual(set(entry["models"]), set(check.COVERAGE))
                    self.assertEqual("false_verdict" in entry["replay"], not quick)
                    for model, result in entry["models"].items():
                        self.assertEqual(set(result["witnesses"]),
                                         set() if quick else set(check.WITNESSES[model]))
                        self.assertEqual(set(result["counterexamples"]),
                                         set() if quick else set(check.MUTANTS[model]))
                reports.append(output)
            self.assertEqual(reports[0], reports[1])


if __name__ == "__main__":
    unittest.main()

"""Frozen adapter for one existing unittest module. Runs only in a guest."""
import importlib
import os
import unittest


def run_suite(entry):
    path = "/src/" + entry
    module = importlib.import_module(entry.removesuffix(".py").replace("/", "."))
    if os.path.realpath(module.__file__) != path or hasattr(module, "load_tests"):
        raise ImportError()
    tests = unittest.TestLoader().loadTestsFromModule(module)

    def members(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from members(item)
            else:
                yield item.id()

    inventory = list(members(tests))
    if not 1 <= len(inventory) <= 64:
        raise ValueError()
    rows = []

    class Collector(unittest.TestResult):
        def addSuccess(self, test):
            rows.append({"name": test.id(), "state": "pass"})

        def addFailure(self, test, err):
            tb = err[2]
            line = None
            while tb:
                if tb.tb_frame.f_code.co_filename == path:
                    line = tb.tb_lineno
                tb = tb.tb_next
            if not line or not issubclass(err[0], AssertionError):
                raise ValueError()
            rows.append({"name": test.id(), "state": "assertion",
                         "line": line, "detail": str(err[1])[:180]})

        def addSubTest(self, test, subtest, err):
            raise ValueError()

    result = Collector()
    tests.run(result)
    if (result.errors or result.skipped or result.expectedFailures or
            result.unexpectedSuccesses or result.testsRun != len(inventory)
            or inventory != [row["name"] for row in rows]):
        raise ValueError()
    return rows

import unittest
from check_port_workflows import ARMS, GROUPS, SCHEMA, score


def small():
    cases = sorted(f"{group}.sample::works" for group in GROUPS)
    arms = {arm: dict(sha256="f"*64, revision="5"*40,
                      results={k: dict(exit=0, failure_site=None, elapsed_ns=30)
                               for k in cases})
            for arm in ARMS}
    return dict(schema=SCHEMA, arms=arms, cases=cases)


class WorkflowAudit(unittest.TestCase):
    def test_every_failure_and_timeout_counts(self):
        x = small()
        for name, code in zip(x["cases"], [99, 101, 124, -9], strict=True):
            x["arms"]["clever"]["results"][name]["exit"] = code
        self.assertEqual(score(x), {"rust": 4, "clever": 0})

    def test_reject_mismatched_cases(self):
        for arm in ARMS:
            x = small()
            x["arms"][arm]["results"].pop(x["cases"][0])
            with self.assertRaises(ValueError):
                score(x)

    def test_refuse_missing_binary_identity_and_ambiguous_verdict(self):
        for arm in ARMS:
            for key in ("revision", "sha256"):
                x = small()
                x["arms"][arm][key] = "fixture"
                with self.assertRaises(ValueError):
                    score(x)
            for key, value in (("exit", False), ("elapsed_ns", -1), ("failure_site", "a.rs:10")):
                x = small()
                x["arms"][arm]["results"][x["cases"][0]][key] = value
                with self.assertRaises(ValueError):
                    score(x)

    def test_refuse_duplicate_names_and_missing_suites(self):
        for operation in (lambda s: s.append(s[-1]), lambda s: s.pop()):
            x = small()
            operation(x["cases"])
            with self.assertRaises(ValueError):
                score(x)


if __name__ == "__main__":
    unittest.main()

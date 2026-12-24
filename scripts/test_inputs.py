"""Check build input coverage independently of the Cargo source hash."""
import re
import unittest

from package import ROOT, check_fingerprint


def inputs():
    roots = [ROOT/"src", ROOT/"tests/fixtures/lanes"]
    files = [p for root in roots for p in root.rglob("*") if p.is_file()]
    files += [ROOT/name for name in ("Cargo.toml", "Cargo.lock", "build.rs", "guest/suite.py", "guest/suite.mjs")]
    return {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in files}


class CheckerInputs(unittest.TestCase):
    def setUp(self):
        self.data = inputs()
        self.image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";',
                                 self.data["src/guest.rs"])
        self.expected = self.fingerprint(self.data)

    def fingerprint(self, data):
        return check_fingerprint(data, self.image.decode(), True)

    def test_file_coverage(self):
        for name in ("src/provider/pages.ld", "guest/suite.py", "guest/suite.mjs", "src/store/recent.rs",
                     "tests/fixtures/lanes/acceptance.json", "tests/fixtures/lanes/graph.py",
                     "tests/fixtures/lanes/correct.patch"):
            with self.subTest(name=name):
                self.assertNotEqual(self.fingerprint({**self.data, name: self.data[name]+b"\n"}), self.expected)
                with self.assertRaises(ValueError):
                    self.fingerprint({k:v for k,v in self.data.items() if k != name})

    def test_addition_and_duplicate(self):
        with self.assertRaises(ValueError):
            self.fingerprint({**self.data, "src/future.rs": b""})
        duplicate = self.data["build.rs"].replace(b'    "src/agent.rs",', b'    "src/agent.rs",\n    "src/agent.rs",')
        with self.assertRaises(ValueError):
            self.fingerprint({**self.data, "build.rs": duplicate})

    def test_unrelated_cases_outside_checker(self):
        without = {k:v for k,v in self.data.items() if not k.endswith("/clear.patch")}
        self.assertEqual(self.fingerprint(without), self.expected)
        self.assertNotEqual(check_fingerprint(self.data, self.image.decode(), False)[1], self.expected[1])


if __name__ == "__main__":
    unittest.main()

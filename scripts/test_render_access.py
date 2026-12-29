"""Check recorded cells, version and permission selection without opening the terminal."""
from hashlib import sha256
import json
import unittest
from xml.etree import ElementTree

import render_access as capture


class AccessScreens(unittest.TestCase):
    def test_erase_and_move_match_editor(self):
        data = capture.tty.PASTE + b"\x1b[2mprevious\r\x1b[K\x1b[0mnew\r\nhello\r\x1b[3C"
        cells, caret = capture.frame(data, 52)
        self.assertEqual([capture.chat.plain(row) for row in cells], ["new", "hello"])
        self.assertEqual(caret, (1, 3))
        self.assertEqual(cells[0][0][1], "0")

    def test_unknown_controls_and_unsupported_colors_stop_rendering(self):
        for case in (b"\x1b[?1049h", b"\x1b[38;5;182m", b"\x1b[3J", b"\x1b[2A"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                capture.frame(capture.tty.PASTE + case + b"word", 80)

    def test_screens_belong_to_the_release_and_show_only_the_demo(self):
        for size, width in (("desktop", 80), ("narrow", 52)):
            root = capture.HERE.parents[1] / "website/assets/access"
            record = json.loads((root / (size + "-capture.json")).read_bytes())
            self.assertEqual(record["binary"], json.loads((root.parent / "terminal/desktop/capture.json").read_bytes())["binary_sha256"])
            self.assertEqual(record["version"], capture.chat.VERSION)
            self.assertEqual(record["columns"], width)
            self.assertEqual(record["commands"], ["/permissions"])
            self.assertIs(record["inference"], False)
            self.assertEqual(record["drivers"], {path.name: capture.chat.lab.sha(path)
                             for path in (capture.HERE, capture.chat.HERE, capture.tty.HERE)})
            self.assertEqual(record["screens"].keys(), capture.TITLES.keys())
            for name, checksum in record["screens"].items():
                raw = (root / (size + "-" + name + ".svg")).read_bytes()
                self.assertEqual(checksum, sha256(raw).hexdigest())
                root_svg = ElementTree.fromstring(raw)
                for element in root_svg.iter():
                    self.assertIn(element.tag.split("}")[-1], {"svg", "title", "desc", "rect", "g", "text", "path"})
                label = root_svg.find("{*}desc").text
                if name == "permissions":
                    for item in ("Offline demo", "Read only", "Trusted", "Sandboxed", "Full access"):
                        self.assertIn(item, label)
                elif name == "picker":
                    self.assertIn("Tab fill", label)
                    for item in capture.NAMES:
                        self.assertIn(item, label)
                else:
                    self.assertIn(capture.DRAFT + capture.NAMES[0], label)
                    self.assertIn("Sandboxed", label)
                    self.assertNotIn("Tab fill", label)

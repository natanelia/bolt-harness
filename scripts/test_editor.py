"""Check the terminal oracle itself, including wrong cursors and stale rows."""
import unittest

import bench_editor as editor


def end_of_draft():
    screen = editor.Screen()
    lines = [editor.PREFIX + editor.LINES[-6],
             *(editor.INDENT + text for text in editor.LINES[-5:])]
    screen.render(("\r\x1b[J" + "\r\n".join(lines)).encode() + editor.anchor(editor.CARET))
    screen.verify(False, editor.CARET)
    return screen


class VisiblePrompt(unittest.TestCase):
    def test_valid_output_needs_only_thirteen_bytes(self):
        screen = end_of_draft()
        expected = [b"@", b"\x1b[D", b"\x1b[C", b"\x1b[D\x1b[K"]
        for out, (_, _, appended, column) in zip(expected, editor.STEPS, strict=True):
            screen.render(out)
            screen.verify(appended, column)

    def test_lost_movement_does_not_count_as_an_echo(self):
        screen = end_of_draft()
        screen.render(b"@")
        with self.assertRaisesRegex(ValueError, "cursor"):
            screen.verify(True, editor.CARET)

    def test_wrong_cells_cannot_hide_behind_a_correct_cursor(self):
        for output in [b"@\x1b[D", b"\x1b[A!\x1b[D\x1b[B", b"\r\x1b[J" + editor.anchor(editor.CARET)]:
            with self.subTest(output=output):
                screen = end_of_draft()
                screen.render(output)
                with self.assertRaisesRegex(ValueError, "Visible draft"):
                    screen.verify(False, editor.CARET)

    def test_unknown_controls_and_invalid_motion_are_rejected(self):
        for movement in [b"\x1b[2K", b"\x1b[0C", b"\x1b[H", b"\x1b[?1049h",
                         b"\x1b[6A", b"\x1b[B", b"\x1b[90C", b"\x1b[12D", b"\x07"]:
            with self.subTest(movement=movement), self.assertRaises(ValueError):
                end_of_draft().render(movement)

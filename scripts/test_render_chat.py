"""Renderer invariants without starting a terminal, model, browser or socket."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as xml

import render_chat as chat

NS = "{http://www.w3.org/2000/svg}"


def welcome(cols):
    """A short synthetic screen with deliberately nonstandard title placement."""
    bar = "─" * (cols - 3)
    title = "      ◈ NymCode  /  New chat" + (f"    v{chat.VERSION}" if cols >= 55 else "")
    intro = f"\r\n{title}\r\nWhat should we build?\r\n/login ChatGPT or Bedrock   /help Guide\r\n"
    keys = "    Ctrl+J New line" if cols >= 55 else ""
    end = f"\x1b[{cols-1}G│"
    lines = [f"╭{bar}╮", "│  Ask NymCode to build, fix, or explain…" + end,
             f"│  / Commands{keys}\x1b[{cols-12}GEnter ↵" + end, f"╰{bar}╯",
             "  gpt-6.2-sol · checkout     ? shortcuts"]
    return (intro.encode() + chat.tty.PASTE + "\r\r\n".join(lines).encode()
            + b"\x1b[3A" + chat.tty.NEW)


def result(saved):
    status, code = ("partial", 5) if saved else ("answered", 0)
    usage = dict(edits=int(saved), local_requests=3, decisions=3, checks=0, guest_attempts=0,
                 chatgpt_requests=0, api_key_calls=0, codex_invocations=0, invalid_actions=0)
    refs = []
    if not saved:
        for path, line in chat.CITATIONS:
            data = chat.SOURCE[path].encode()
            start = data.index(b"    return max" if path == chat.PRICE else b"def delivery_fee")
            refs.append({"path": path, "line": line, "revision": "a", "from": start, "to": len(data),
                         "content": chat.digest("bolt.span/1", data[start:])})
    receipt = dict(answer=chat.CHANGE if saved else chat.ANSWER, intent="chat", provider="local",
                   status=status, exit=code, host_changes=saved, unresolved_effects=[], contract=None,
                   local=dict(fixture=True), usage=usage, references=refs, base="a")
    return dict(schema="bolt.event/1", event="terminal", seq=1, task="example",
                status=status, exit=code, receipt=receipt)


def replay(event, saved=False):
    completed = SimpleNamespace(stdout=json.dumps(event).encode(), stderr=b"", returncode=event["exit"])
    with patch.object(chat.subprocess, "run", return_value=completed):
        return chat.receipt("nymcode", Path("home"), Path("example.nymcode"), saved)


class ChatCapture(unittest.TestCase):
    def test_scripted_reads_and_single_edit(self):
        self.assertEqual((chat.HERE.parents[1] / "examples/checkout" / chat.SHIP).read_bytes(),
                         chat.SOURCE[chat.SHIP].encode())
        ctx = dict(mode="chat", goal=chat.ASK, base="v1", recent=[],
                   files=[dict(path=p, editable=True) for p in chat.SOURCE])
        for i, (path, line) in enumerate(chat.CITATIONS):
            op = chat.decide(ctx)
            self.assertEqual((op["op"], op["path"], op["start"]), ("inspect", path, line))
            ctx["recent"].append(dict(op="inspect", result=dict(span=f"span{i}")))
        self.assertEqual(chat.decide(ctx), dict(op="finish", refs=["span0", "span1"], answer=chat.ANSWER))
        ctx["goal"] = chat.FIX
        ctx["recent"].pop()
        self.assertEqual(chat.decide(ctx), dict(op="change", base="v1", edits=[
            dict(span="span0", old=chat.OLD, new=chat.NEW)]))
        ctx["recent"] = [dict(op="change")]
        self.assertEqual(chat.decide(ctx), dict(op="finish", refs=[], answer=chat.CHANGE))
        for wrong in (dict(files=[]), dict(goal="unrelated"), dict(mode="fix")):
            with self.assertRaises(ValueError):
                chat.decide({**ctx, **wrong})

    def test_only_checked_references_and_explicit_unverified_status(self):
        self.assertEqual(replay(result(False))["citations"], ["shop/pricing.py:6", "shop/shipping.py:4"])
        self.assertEqual(replay(result(True), True), dict(status="partial", host_changes=True,
                                                        checks=0, citations=[]))
        for bad in (dict(revision="prior"), {"from": 0}, dict(content="changed"), dict(line=7)):
            event = result(False)
            event["receipt"]["references"][0].update(bad)
            with self.assertRaises(ValueError):
                replay(event)
        for bad in (dict(status="verified"), dict(host_changes=False), dict(unresolved_effects=["write"]),
                    dict(provider="chatgpt"), dict(local=dict(fixture=False))):
            event = result(True)
            event["receipt"].update(bad)
            with self.assertRaises(ValueError):
                replay(event, True)
        for operation in ("checks", "guest_attempts", "chatgpt_requests", "api_key_calls", "codex_invocations"):
            event = result(True)
            event["receipt"]["usage"][operation] = 1
            with self.assertRaises(ValueError):
                replay(event, True)

    def test_geometry_and_accessibility(self):
        for columns in (52, 72, 80, 86):
            rows, cursor = chat.view("welcome", welcome(columns), columns)
            self.assertEqual(cursor, (4, 3))
            raw, (width, height) = chat.svg("welcome", rows, cursor, columns)
            root = xml.fromstring(raw)
            self.assertEqual(root.attrib["viewBox"], f"0 0 {width} {height}")
            self.assertEqual(root.attrib["role"], "img")
            self.assertIn(chat.VERSION, root.findtext(NS+"title"))
            self.assertIn("signed-out", root.findtext(NS+"desc"))
            self.assertEqual({n.tag.removeprefix(NS) for n in root.iter()},
                             {"svg", "g", "title", "desc", "path", "text", "rect"})
            self.assertEqual(len(root.findall(".//"+NS+"path")), 6)
            pad = 12 if columns == 52 else 20
            # Nonstandard captured indentation must survive. Every word starts
            # on its real cell even if a browser collapses all repeated spaces.
            first = root.find(".//"+NS+"text")
            self.assertEqual(int(first.attrib["x"].split()[0]), pad + 6 * chat.CELL)
            for node in root.findall(".//"+NS+"text"):
                self.assertEqual(node.text, " ".join(node.text.split()))
                xs = list(map(int, node.attrib["x"].split()))
                self.assertEqual(len(xs), len(node.text))
                self.assertTrue(all(pad <= x <= width - pad - chat.CELL for x in xs))
                self.assertTrue(all(b - a == chat.CELL for a, b in zip(xs, xs[1:])))

    def test_ansi_colors_and_markup_remain_plain_text(self):
        rows = chat.runs("\x1b[31m-    old\x1b[0m\x1b[13G\x1b[32m+    new\x1b[0m", 52)
        self.assertEqual(rows, [(0, "31", "-    old"), (12, "32", "+    new")])
        text = '<script>&"test"</script>'
        fragment = chat.glyphs(0, 0, chat.COLORS["31"], "31", text)
        node = xml.fromstring(fragment)
        self.assertEqual(node.text, text)
        self.assertFalse(list(node))
        self.assertEqual(node.attrib["fill"], chat.COLORS["31"])

    def test_ambiguous_or_unexpected_bytes_stop_rendering(self):
        for bad in ("\x1b]8;link", "\x1b[8mhide", "\x1b[2J", "\x1b[1mopen", "\x1b[73G",
                    "x\x1b[1G", "xx\t", "e\u0301", "\u202e", "界", "x"*72):
            with self.assertRaises(ValueError):
                chat.runs(bad, 72)
        ok = welcome(80)
        for bad in (ok[:-2], ok.replace(b"Guide", b"private"), ok.replace(b"gpt-6.2-sol", b"personal"),
                    ok.replace(b"NymCode", b"<svg onload='wrong'>"), b"\x1b]52;data" + ok,
                    ok.replace(chat.tty.NEW, b"\r\x1b[4C")):
            with self.assertRaises(ValueError):
                chat.view("welcome", bad, 80)

    def test_sibling_example_needs_current_sandbox_inputs(self):
        p = dict(live=True, sandboxed=True, private_edits=True, project_edits=False, host_commands=False)
        ctx = dict(goal=chat.TRY, mode="chat", permissions=p, base="r0", recent=[])
        self.assertEqual(chat.decide(ctx)["path"], "../billing/fees.py")
        ctx["recent"].append(dict(op="inspect", result=dict(
            span="s33", text=chat.SIBLING_SOURCE, copy="folder1/fees.py")))
        self.assertEqual(chat.decide(ctx), dict(op="change", base="r0",
                         edits=[dict(span="s33", old="550", new="600")]))
        for change in (dict(private_edits=False), dict(host_commands=True), dict(sandboxed=False)):
            with self.assertRaises(ValueError):
                chat.decide(dict(ctx, permissions=dict(p, **change)))
        ctx["recent"].append(dict(op="change", result=dict(changed=["folder1/fees.py"])))
        self.assertEqual(chat.decide(ctx), dict(op="finish", refs=[], answer=chat.SUMMARY))

    def test_sandbox_image_requires_a_private_unverified_change(self):
        def private_result(**changes):
            event = result(True)
            box = dict(changed_files=1, private_edits=1, verified=False, patch_bytes=111, prior=None)
            event["receipt"].update(answer=chat.SUMMARY, sandboxed=box, host_changes=False)
            event["receipt"].update(changes)
            proc = SimpleNamespace(stdout=json.dumps(event).encode(), stderr=b"", returncode=5)
            with patch.object(chat.subprocess, "run", return_value=proc):
                return chat.private_evidence("nymcode", Path("home"), Path("example.nymcode"))

        self.assertIs(private_result()["host_changes"], False)
        for change in (dict(host_changes=True), dict(status="verified"), dict(unresolved_effects=["x"]),
                       dict(answer="not this example")):
            with self.assertRaises(ValueError):
                private_result(**change)

    @unittest.skipUnless(chat.shutil.rmtree.avoids_symlink_attacks, "requires a local Linux temp folder")
    def test_reserved_source_directory_never_reused_or_cleaned(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True), \
                patch.object(chat, "SHOP", Path(directory)), patch.object(chat, "exercise") as exercise:
            file = Path(directory) / "original"
            file.write_bytes(b"untouched")
            with self.assertRaises(FileExistsError):
                chat.capture(file, 80)
            exercise.assert_not_called()
            self.assertEqual(file.read_bytes(), b"untouched")

    def test_existing_directory_no_dispatch(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(chat, "capture") as capture, \
                patch.object(chat.sys, "argv", ["render_chat.py", "nymcode", "--out", directory]), \
                patch.object(chat.sys, "stderr"), self.assertRaises(SystemExit):
            chat.main()
        capture.assert_not_called()

    def test_unexpected_version_stops_before_pty(self):
        old = SimpleNamespace(stderr=b"", returncode=0, stdout=b"nymcode 5.0.0-alpha.10\n")
        with tempfile.TemporaryDirectory() as folder, patch.object(chat.subprocess, "run", return_value=old), \
                patch.object(chat, "launch") as launch, self.assertRaisesRegex(ValueError, "alpha.16"):
            chat.exercise("nymcode", Path(folder), 52)
        launch.assert_not_called()

    def test_geometry_and_policy_checked_before_dispatch(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(chat, "exercise") as exercise:
            for cols in (32, 53, 87):
                with self.assertRaisesRegex(ValueError, "columns"):
                    chat.capture(Path("unused"), cols)
            with patch.dict(os.environ, NYMCODE_MANAGED_POLICY="managed"), self.assertRaisesRegex(ValueError, "unmanaged"):
                chat.capture(Path("unused"), 80)
            exercise.assert_not_called()

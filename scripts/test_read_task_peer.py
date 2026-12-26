"""In-memory controls for the offline native read fixture. No CLI or listener."""
from copy import deepcopy
import hashlib
import json
import unittest

from check_evidence import digest
import read_task_peer as peer


CYCLE = 7
SOURCE, ANSWER = peer.fixture(CYCLE)
ARMS = ("bolt", "pi", "claude", "codex")
BASE = "a"*64
END = SOURCE.count("\n")
LABEL = "label.py"
TOOL_ID = "toolu_example"
CALL_ID = "call_example"
COMMAND = "cat /work/label.py"
ERRORS = (ValueError, KeyError, IndexError, TypeError)


def line(row):
    return (json.dumps(row) + "\n").encode()


def span():
    return dict(base="r0", path=LABEL, start=1, end=END, text=SOURCE, span="s1",
                more=False, new_file=False, editable=False)


def request(arm, second=False):
    """Representative decoded client frames with a linked read on the second turn."""
    if arm == "bolt":
        recent = [dict(op="inspect", base="r0", result=span())] if second else []
        state = dict(mode="ask", goal=peer.PROMPT, recent=recent, base="r0")
        return dict(prompt="Instructions\n" + json.dumps(state), max_tokens=4096,
                    model=hashlib.sha256(b"bolt.local/1 deterministic fixture").hexdigest())
    if arm == "codex":
        items = [dict(role="user", type="message", content=[dict(type="input_text", text=peer.PROMPT)])]
        if second:
            items.extend([
                dict(type="function_call", call_id=CALL_ID, name="exec_command",
                     arguments=json.dumps(dict(cmd=COMMAND))),
                dict(type="function_call_output", call_id=CALL_ID,
                     output="Wall time: 0.02 seconds\nProcess exited with code 0\nOutput:\n" + SOURCE)])
        return dict(model=peer.MODEL, stream=True, input=items, tools=[dict(type="function", name="exec_command")])

    name = "Read" if arm == "claude" else "read"
    messages = [dict(role="user", content=[dict(type="text", text=peer.PROMPT)])]
    if second:
        content = SOURCE
        path = "path"
        if arm == "claude":
            path = "file_path"
            content = "\n".join(f"{i}\t{s}" for i, s in enumerate(SOURCE.split("\n"), 1))
        use = dict(type="tool_use", id=TOOL_ID, name=name, input={path: "/work/label.py"})
        result = dict(type="tool_result", tool_use_id=TOOL_ID, content=content)
        messages.extend([dict(role="assistant", content=[use]), dict(role="user", content=[result])])
    return dict(model=peer.MODEL, stream=True, messages=messages, tools=[dict(name=name)])


def reply(exchange, body):
    return exchange.reply(body, len(json.dumps(body).encode()))


def bolt_terminal():
    ref = {"path": LABEL, "revision": BASE, "from": 0, "to": len(SOURCE.encode()), "line": 1,
           "content": digest("bolt.span/1", SOURCE.encode())}
    receipt = dict(status="answered", base=BASE, answer=ANSWER, provider="local", references=[ref],
                   host_changes=False, exit=0, unresolved_effects=[], usage=dict(local_requests=2, decisions=2))
    return dict(event="terminal", exit=0, status="answered", receipt=receipt)


def codex_events():
    read = dict(type="command_execution", command=f"/bin/bash -lc '{COMMAND}'",
                aggregated_output=SOURCE, status="completed", exit_code=0)
    return [dict(type="turn.started"), dict(type="item.completed", item=read),
            dict(type="item.completed", item=dict(type="agent_message", text=ANSWER)),
            dict(type="turn.completed")]


class ReadExchange(unittest.TestCase):
    def test_exactly_two_requests_per_arm(self):
        for arm in ARMS:
            with self.subTest(arm=arm):
                exchange = peer.Exchange(arm, CYCLE)
                first = reply(exchange, request(arm))
                self.assertNotIn(ANSWER, str(first))
                if arm == "bolt":
                    self.assertEqual(first["action"], dict(op="inspect", path=LABEL, start=1, end=0, query=""))
                else:
                    events = [json.loads(s[6:]) for s in first.splitlines() if s.startswith(b"data: ")]
                    if arm == "codex":
                        call, = events[-1]["response"]["output"]
                        self.assertEqual((call["name"], call["call_id"]), ("exec_command", CALL_ID))
                        self.assertEqual(json.loads(call["arguments"]), {"cmd": COMMAND})
                    else:
                        call = events[1]["content_block"]
                        expected = ("read", "path") if arm == "pi" else ("Read", "file_path")
                        self.assertEqual((call["name"], call["id"]), (expected[0], TOOL_ID))
                        self.assertEqual(json.loads(events[2]["delta"]["partial_json"]), {expected[1]: "/work/label.py"})
                evidence = request(arm, True)
                self.assertEqual(peer.extract(arm, evidence), SOURCE)
                self.assertIn(ANSWER, str(reply(exchange, evidence)))
                self.assertEqual(exchange.result, hashlib.sha256(SOURCE.encode()).hexdigest())
                with self.assertRaises(ValueError):
                    reply(exchange, evidence)
                self.assertEqual(len(exchange.requests), 2)

    def reject_second(self, arm, body):
        exchange = peer.Exchange(arm, CYCLE)
        reply(exchange, request(arm))
        with self.assertRaises(ERRORS):
            reply(exchange, body)
        self.assertEqual(len(exchange.requests), 1)

    def test_missing_prompt_premature_answer_and_bad_sizes(self):
        for arm in ARMS:
            for size in (-1, 0, peer.MAX_BODY+1):
                with self.subTest(arm=arm, size=size), self.assertRaises(ValueError):
                    peer.Exchange(arm, CYCLE).reply(request(arm), size)
            body = json.loads(json.dumps(request(arm)).replace(peer.PROMPT, "other instruction"))
            for bad in (body, dict(request(arm), premature=ANSWER)):
                with self.subTest(arm=arm), self.assertRaises(ValueError):
                    reply(peer.Exchange(arm, CYCLE), bad)

    def test_prompt_must_be_the_user_request(self):
        for arm in ARMS:
            body = request(arm)
            if arm == "bolt":
                body["prompt"] = peer.PROMPT + "\n" + json.dumps(dict(mode="ask", goal="other", recent=[]))
            else:
                body["tools"][0]["description"] = peer.PROMPT
                history = body["input" if arm == "codex" else "messages"]
                history[-1]["content"][0]["text"] = "other instruction"
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                reply(peer.Exchange(arm, CYCLE), body)

    def test_protocol_and_catalog(self):
        for arm in ("pi", "claude", "codex"):
            for change in (dict(model="unexpected"), dict(stream=False), dict(stream=1)):
                with self.subTest(arm=arm, change=change):
                    with self.assertRaises(ValueError):
                        reply(peer.Exchange(arm, CYCLE), dict(request(arm), **change))
                    self.reject_second(arm, dict(request(arm, True), **change))
            with self.assertRaises(ValueError):
                reply(peer.Exchange(arm, CYCLE), dict(request(arm), tools=[dict(name="other")]))

    def test_missing_ambiguous_and_wrong_spans(self):
        for recent in ([], [dict(result=span())]*2, [dict(result={})]):
            self.reject_second("bolt", dict(request("bolt"), prompt=json.dumps(dict(recent=recent))))
        for change in (dict(path="other.py"), dict(span="s2"), dict(start=2), dict(end=END-1),
                       dict(start=True), dict(base="r1"), dict(more=True), dict(editable=True),
                       dict(new_file=True), dict(text=SOURCE[:-1]), dict(text=ANSWER)):
            with self.subTest(fields=list(change)):
                body = request("bolt", True)
                state = json.loads(body["prompt"].splitlines()[-1])
                state["recent"][0]["result"].update(change)
                body["prompt"] = json.dumps(state)
                self.reject_second("bolt", body)

    def test_messages_result_link_and_complete_content(self):
        for arm in ("pi", "claude"):
            for change in (dict(id="other"), dict(name="write"), dict(input={"path": "/work/other.py"})):
                with self.subTest(arm=arm, call=list(change)):
                    body = request(arm, True)
                    body["messages"][-2]["content"][0].update(change)
                    self.reject_second(arm, body)
            for change in (dict(is_error=True), dict(tool_use_id="other"), dict(type="text"),
                           dict(content=ANSWER), dict(content=SOURCE[:-1]), dict(content="")):
                with self.subTest(arm=arm, change=list(change)):
                    body = request(arm, True)
                    body["messages"][-1]["content"][0].update(change)
                    self.reject_second(arm, body)
            for duplicate in ("part", "message"):
                with self.subTest(arm=arm, duplicate=duplicate):
                    body = request(arm, True)
                    items = body["messages"] if duplicate == "message" else body["messages"][-1]["content"]
                    items.append(deepcopy(items[-1]))
                    self.reject_second(arm, body)
        body = request("claude", True)
        part = body["messages"][-1]["content"][0]
        part["content"] = part["content"].replace("\n33\t", "\n32\t")
        self.reject_second("claude", body)

    def test_responses_requires_one_linked_successful_command(self):
        body = request("codex", True)
        for change in (dict(call_id="other"), dict(name="other"), dict(arguments='{"cmd":"cat /work/other.py"}')):
            with self.subTest(call=list(change)):
                bad = deepcopy(body)
                bad["input"][-2].update(change)
                self.reject_second("codex", bad)
        original = body["input"][-1]["output"]
        for change in (dict(call_id="other"), dict(type="function_call"), dict(output=SOURCE),
                       dict(output=original[:-1]), dict(output=original.replace("code 0", "code 1")),
                       dict(output="Process exited with code 1\n" + original)):
            with self.subTest(change=list(change)):
                bad = deepcopy(body)
                bad["input"][-1].update(change)
                self.reject_second("codex", bad)
        body["input"].append(deepcopy(body["input"][-1]))
        self.reject_second("codex", body)


class VisibleAnswer(unittest.TestCase):
    def test_named_metadata_fallback_only(self):
        event = dict(type="item.completed", item=dict(type="error", message=peer.CODEX_METADATA_WARNING))
        turn, *body = codex_events()
        data = b"".join(map(line, [turn, event, *body]))
        self.assertEqual(peer.answer_line("codex", data, ANSWER), (len(data)-len(line(body[-1])), True))
        for invalid in ([event, event], [dict(event, item=dict(type="error", message="Network failure"))],
                        [dict(event, item=dict(type="other"))]):
            with self.assertRaises(ValueError):
                peer.answer_line("codex", b"".join(map(line, [turn, *invalid, *body])), ANSWER)

    def test_final_line_and_no_tool_echo(self):
        events = codex_events()
        out = b"".join(map(line, events))
        self.assertEqual(peer.answer_line("codex", out, ANSWER), (len(out)-len(line(events[-1])), False))
        self.assertIn(ANSWER.encode(), line(events[1]))  # The earlier tool echo must be ignored.
        for invalid in (events[:2] + events[3:], events[:-1], events + [events[-1]],
                        [events[0], events[2], events[1], events[3]], events[:3] + events[2:],
                        [dict(type="turn.failed"), *events]):
            with self.subTest(length=len(invalid)), self.assertRaises(ERRORS):
                peer.answer_line("codex", b"".join(map(line, invalid)), ANSWER)
        for change in (dict(exit_code=1), dict(aggregated_output=SOURCE[:-1])):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                bad = deepcopy(events)
                bad[1]["item"].update(change)
                peer.answer_line("codex", b"".join(map(line, bad)), ANSWER)

    def test_one_consistent_bolt_receipt(self):
        event = bolt_terminal()
        self.assertEqual(peer.answer_line("bolt", line(event), ANSWER), (len(line(event)), False))
        for change in (dict(answer=SOURCE), dict(status="failed"), dict(exit=1),
                       dict(unresolved_effects=["unknown"]), dict(host_changes=True),
                       dict(references=[]), dict(references=event["receipt"]["references"]*2)):
            with self.subTest(fields=list(change)), self.assertRaises(ERRORS):
                bad = deepcopy(event)
                bad["receipt"].update(change)
                peer.answer_line("bolt", line(bad), ANSWER)
        for key, value in (("path", "other.py"), ("line", 2), ("from", 1), ("to", 3),
                           ("revision", "b"*64), ("content", "0"*64)):
            with self.subTest(key=key), self.assertRaises(ERRORS):
                bad = deepcopy(event)
                bad["receipt"]["references"][0][key] = value
                peer.answer_line("bolt", line(bad), ANSWER)

    def test_truncation_duplicate_and_wrong_final_values(self):
        claude = dict(type="result", subtype="success", is_error=False, num_turns=2, result=ANSWER)
        for arm, out in (("bolt", line(bolt_terminal())), ("pi", (ANSWER+"\n").encode()),
                         ("claude", line(claude)), ("codex", b"".join(map(line, codex_events())))):
            for bad in (out[:-1], out+out, out.replace(ANSWER.encode(), b"wrong")):
                with self.subTest(arm=arm), self.assertRaises(ERRORS):
                    peer.answer_line(arm, bad, ANSWER)
            self.assertGreater(peer.answer_line(arm, out, ANSWER)[0], 0)
        for change in (dict(is_error=True), dict(num_turns=1), dict(subtype="failure")):
            with self.assertRaises(ValueError):
                peer.answer_line("claude", line(dict(claude, **change)), ANSWER)
        with self.assertRaises(ValueError):
            peer.answer_line("pi", SOURCE.encode(), ANSWER)


if __name__ == "__main__":
    unittest.main()

"""One generated project and one ephemeral Codex CLI in the private namespace."""
from hashlib import sha256
import os
from pathlib import Path
import re
import resource
import socket
import subprocess
import sys
import time

if __name__ == "__main__":
    if (__file__ != "/measure" or Path.cwd() != Path("/work") or sys.argv[1:] != ["/app/bin/codex"]
            or not sys.flags.isolated or os.environ.get("HOME") != "/home/bench"
            or {name for _, name in socket.if_nameindex()} != {"lo"}):
        raise SystemExit("Use transfer.py.")
    sys.path.insert(0, "/fixture")

import local_pi_transfer_worker as common
import local_worker as pilot
import read_task_peer as read
from read_task_peer import decode, encode, require

ROOT = read.PROJECT
LIST = r"printf '%s\n' *"
NAME = re.compile(r"[a-z]+\.(?:py|js|ts)")
ASSIGNMENT = re.compile(
    r"""(?:export const )?[a-zA-Z_][a-zA-Z_0-9]* = (?:[0-9]+|'[a-zA-Z0-9 /]+'|"[a-zA-Z0-9 /]+");?""")
ADAPTER = (
    "Local Responses adapter. Follow the supplied instructions and conversation. Return one JSON action. "
    'For exec_command choose {"action":{"name":"ls","arguments":{"path":"."}}} to list this project, '
    'or {"action":{"name":"read","arguments":{"path":"<file>"}}} to read a project file in full. '
    'When editing is enabled, request a literal patch to a previously read assignment with '
    '{"action":{"name":"edit","arguments":{"path":"<file>","edits":[{"oldText":"<unique text>",'
    '"newText":"<replacement>"}]}}}. No arbitrary commands are available. '
    'To reply use {"action":{"answer":"<text>","refs":["<relative path>:<line number>"]}}. '
    "Use refs=[] if citations are unnecessary. Each reference is displayed on its own line after the exact "
    "answer. The JSON below is the Responses request.\n"
)


def request(body, editable):
    # Use the pilot's complete model-visible projection. Change only our adapter and grammar.
    command, = [tool for tool in body["tools"] if tool.get("name") == "exec_command"]
    require(command.get("description") and command.get("parameters")
            and (body.get("instructions") or any(i.get("role") in ("developer", "system") for i in body["input"])))
    frame = pilot.provider_request("codex", body)
    require(frame["prompt"].startswith(pilot.ADAPTER))
    return dict(frame, prompt=ADAPTER + frame["prompt"][len(pilot.ADAPTER):], response_schema=common.schema(editable))


def snapshot(names):
    require({p.name for p in ROOT.iterdir()} == set(names))
    return {name: pilot.edit.bytestream(ROOT / name) for name in names}


def patch(path, text, edits):
    """Construct a quoted, single-file patch from disjoint matches in the observed bytes."""
    require(NAME.fullmatch(path))
    spans = []
    for item in edits:
        old, new = item["oldText"], item["newText"]
        start = text.find(old)
        require(old and start >= 0 and text.find(old, start + 1) < 0 and "\n" not in old + new)
        spans.append((start, start + len(old), new))
    changed, limit = text, len(text)
    for start, end, new in sorted(spans, reverse=True):
        require(end <= limit)
        changed, limit = changed[:start] + new + changed[end:], start
    require(changed != text and len(changed.encode()) <= 4096 and changed.endswith("\n"))
    lines = []
    for before, after in zip(text.split("\n"), changed.split("\n"), strict=True):
        if before != after:
            # No new directives, delimiters, control bytes or executable expressions.
            require(ASSIGNMENT.fullmatch(before) and ASSIGNMENT.fullmatch(after))
            lines.extend(["@@", "-" + before, "+" + after])
    command = "\n".join(["apply_patch <<'PATCH'", "*** Begin Patch", "*** Update File: " + path,
                         *lines, "*** End Patch", "PATCH"])
    return command, changed


def prepare(action, files, inspected, editable, edits):
    """The operation and path come from the fixed grammar and generated names, never a shell string."""
    allowed = common.approved(action, files, inspected, editable, edits)
    require(allowed is not None and all(NAME.fullmatch(name) for name in files))
    op, path = allowed
    after = dict(files)
    if op == "ls":
        command = LIST
    elif op == "read":
        command = "cat /work/" + path
    elif op == "edit":
        command, after[path] = patch(path, files[path], action["arguments"]["edits"])
    else:
        require(op == "finish")
        command = None
    return op, path, command, after


def stream(index, command, answer, result):
    """Exactly one native Responses function call or one assistant message per decision."""
    require((command is None) != (answer is None))
    events = read.responses(answer)
    created, start, delta, done, end = events
    created["response"]["id"] = end["response"]["id"] = f"resp_{index}"
    if command is not None:
        start["item"].update(id=f"fc_{index}", call_id=f"call_{index}")
        delta.update(item_id=start["item"]["id"], delta=encode(dict(cmd=command)).decode())
        done["item"] = dict(start["item"], arguments=delta["delta"], status="completed")
        end["response"]["output"] = [done["item"]]
    before, after = result["input_tokens"], result["output_tokens"]
    require(type(before) is type(after) is int and 0 <= before <= 16384 and 0 <= after <= 4096
            and before + after <= 16384 and bool(before) == bool(after))
    end["response"]["usage"] = dict(input_tokens=before, output_tokens=after, total_tokens=before + after)
    return b"".join(b"event: " + item["type"].encode() + b"\ndata: " + encode(item) + b"\n\n" for item in events)


def confirm(op, path, output, files):
    if op == "edit":
        wall = r"Wall time: [0-9]+(?:\.[0-9]+)? seconds\nOutput:\n"
        require(re.fullmatch(wall + "Exit code: 0\n" + wall + r"Success\. Updated the following files:\nM "
                             + re.escape(path) + "\n", output))
        return files[path]
    prefix, divider, text = output.partition("\nOutput:\n")
    exits = [line for line in prefix.splitlines() if line.startswith("Process exited")]
    expected = files[path] if op == "read" else "".join(name + "\n" for name in sorted(files))
    require(divider and exits == ["Process exited with code 0"] and text == expected)
    return text


class Exchange:
    arm = "codex"

    def __init__(self, spec):
        self.model, self.goal = spec["model"], spec["goal"]
        self.editable, self.files = spec["edit"], spec["files"]
        self.task = "edit" if self.editable else "read"
        self.failed, self.auxiliary, self.status = False, 0, "no_request"
        self.inspected, self.edits = set(), 0
        self.history, self.calls = [], []
        self.pending = self.rendered = self.answer = self.refs = None

    def observe(self, items):
        pairs = [i for i in items if i.get("type") in ("function_call", "function_call_output")]
        if self.pending is None:
            require(not pairs and not self.calls)
            return
        call = self.calls[-1]
        op, path = call["op"], call.get("path")
        command, after = self.pending
        require(len(pairs) == len(self.history) + 2 and pairs[:-2] == self.history and items[-2:] == pairs[-2:])
        use, result = pairs[-2:]
        require(use["type"] == "function_call" and use["name"] == "exec_command"
                and result["type"] == "function_call_output" and decode(use["arguments"]) == dict(cmd=command)
                and use["call_id"] == result["call_id"] == f"call_{len(self.calls)}")
        evidence = confirm(op, path, result["output"], after)
        require(snapshot(after) == after)
        if op == "read":
            self.inspected.add(path)
        elif op == "edit":
            self.inspected.discard(path)
        call.update(ack=True, evidence=common.proof(evidence))
        self.files, self.history, self.pending = after, pairs, None

    def reply(self, body, size):
        require(not self.failed and not self.auxiliary and self.rendered is None)
        self.status = "invalid_request"
        items = body["input"]
        require(0 < size <= read.MAX_BODY and body["model"] == self.model and body["stream"] is True
                and any(i.get("role") == "user" and any(p.get("text") == self.goal for p in i["content"])
                        for i in items))
        frame = request(body, self.editable)
        self.status = "tool_not_confirmed"
        self.observe(items)
        self.status = "decisions"
        require(len(self.calls) < 4)
        self.status = "inference"
        system = [body.get("instructions"), *(i for i in items if i.get("role") in ("developer", "system"))]
        call = dict(op="unreported", request_bytes=size, ack=False, prompt_sha256=common.proof(frame["prompt"]),
                    system_sha256=sha256(encode(system)).hexdigest(),
                    tools_sha256=sha256(encode(body["tools"])).hexdigest())
        self.calls.append(call)
        pilot.send(dict(request=frame))
        line = sys.stdin.buffer.readline(65538)
        require(line.endswith(b"\n") and len(line) <= 65537)
        result = decode(line)
        require(set(result) == {"action", "input_tokens", "output_tokens"})
        action = result["action"]
        call["op"] = "withheld"
        self.status = "outside_scope"
        op, path, command, after = prepare(action, self.files, self.inspected, self.editable, self.edits)
        self.status = "delivery"
        require(snapshot(self.files) == self.files)
        call["op"] = op
        if op == "finish":
            self.rendered = "\n".join([action["answer"], *action["refs"]])
            self.answer = common.proof(action["answer"])
            self.refs = sha256(encode(action["refs"])).hexdigest()
        else:
            if path is not None:
                call["path"] = path
            self.edits += int(op == "edit")
            self.pending = command, after
        return stream(len(self.calls), command, self.rendered, result)


def delivery(output, calls, rendered):
    """Cross-check each acknowledged result against the actual CLI's JSON event stream."""
    rows, _ = pilot.edit.records(output)
    require(rendered is not None and rows[-1]["type"] == "turn.completed"
            and sum(r["type"] == "turn.completed" for r in rows) == 1
            and not any(r["type"] in ("error", "turn.failed") for r in rows))
    completed = [r["item"] for r in rows if r["type"] == "item.completed"]
    warnings = [i["message"] for i in completed if i["type"] == "error"]
    require(warnings in ([], [read.CODEX_METADATA_WARNING]))
    events = [i for i in completed if i["type"] != "error"]
    require(len(events) == len(calls) and calls[-1]["op"] == "finish"
            and events[-1]["type"] == "agent_message" and events[-1]["text"] == rendered)
    for event, call in zip(events[:-1], calls[:-1], strict=True):
        require(call["ack"] and event["status"] == "completed")
        if call["op"] == "edit":
            require(event["type"] == "file_change"
                    and event["changes"] == [dict(path=str(ROOT / call["path"]), kind="update")])
        else:
            require(call["op"] in ("ls", "read") and event["type"] == "command_execution"
                    and type(event["exit_code"]) is int and event["exit_code"] == 0
                    and common.proof(event["aggregated_output"]) == call["evidence"])
    return bool(warnings)


def run(spec):
    require(__file__ == "/measure" and sys.argv[1:] == ["/app/bin/codex"] and Path.cwd() == ROOT)
    files = spec["files"]
    require(type(spec["edit"]) is bool and len(files) == 3 and all(NAME.fullmatch(name) for name in files)
            and bool(os.statvfs(ROOT).f_flag & os.ST_RDONLY) is not spec["edit"])
    if spec["edit"]:
        for name, text in files.items():
            with (ROOT / name).open("xb") as out:
                out.write(text.encode())
    require(snapshot(files) == files)
    session = Exchange(spec)
    args = pilot.arguments(session, 240, "minimal")
    require(args[-2] == "--" and args[-1] in (read.PROMPT, pilot.edit.PROMPT))
    args[-1] = spec["goal"]
    start = time.monotonic()
    fallback = None
    try:
        code, output, err = pilot.launch(["/app/bin/codex", *args], start + 240)
    except (TimeoutError, subprocess.TimeoutExpired):
        code, output, err = None, b"", b""
        session.status = "deadline"
    wall = round((time.monotonic() - start) * 1e6)
    observed = snapshot(files)
    if not session.failed and not session.auxiliary and code == 0:
        session.status = "wrong_delivery"
        try:
            require(observed == session.files and (not err or err.strip() == pilot.edit.LOG["codex"]))
            fallback = delivery(output, session.calls, session.rendered)
            session.calls[-1]["ack"] = True
            session.status = "delivered"
        except (KeyError, ValueError, IndexError, TypeError):
            pass
    result = dict(status=session.status, exit=code, auxiliary=session.auxiliary, metadata_fallback=fallback,
                  answer=session.answer, refs=session.refs, calls=session.calls, project=common.project(observed),
                  files={name: common.proof(text) for name, text in observed.items()},
                  stdout_bytes=len(output), stderr_bytes=len(err), wall_us=wall,
                  child_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    pilot.send(dict(result=result))


if __name__ == "__main__":
    os.umask(0o077)
    run(decode(Path("/test.json").read_bytes()))

"""Private Messages adapter for the eight generated project tasks."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import subprocess
import sys
import time

if __name__ == "__main__":
    if (__file__ != "/measure" or sys.argv[1:] != ["/app/claude"] or Path.cwd() != Path("/work")
            or os.environ.get("HOME") != "/home/bench"
            or os.environ.get("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC") != "1"
            or {name for _, name in socket.if_nameindex()} != {"lo"}):
        raise SystemExit("Use claude_transfer.py in the offline lab.")
    sys.path.insert(0, "/fixture")

import edit_task_peer as edit
import local_pi_transfer_worker as pi
from local_pi_transfer_worker import isolated, messages, project, proof
from read_task_peer import decode, encode, require

ROOT = Path("/work")
TOOLS = {"Glob": "ls", "Read": "read", "Edit": "edit"}
ADAPTER = (
    "Local Messages adapter. Follow the supplied instructions and conversation. Return one JSON action. "
    'Tool calls use {"action":{"name":"<tool>","arguments":{...}}}. '
    'To list the project use Glob with {"pattern":"*","path":"/work"}. '
    "Only list the project, Read a project file in full or Edit a previously read file if edits are enabled. "
    "Use absolute file_path values and replace_all=false for a single literal edit. "
    'To reply use {"action":{"answer":"<text>","refs":["<relative path>:<line number>"]}}. '
    "Use refs=[] if citations are unnecessary. The reply is displayed as your exact answer followed by "
    "each citation on its own line. The JSON below is the Messages request.\n"
)


def schema(editable):
    obj = isolated.obj
    text = dict(type="string")

    def tool(name, **fields):
        return obj(name=dict(type="string", enum=[name]), arguments=obj(**fields))

    choices = [tool("Glob", pattern=text, path=text), tool("Read", file_path=text)]
    if editable:
        choices.append(tool("Edit", file_path=text, old_string=text, new_string=text,
                            replace_all=dict(type="boolean", enum=[False])))
    choices.append(pi.schema(False)["properties"]["action"]["anyOf"][-1])
    return obj(action=dict(anyOf=choices))


def approved(action, files, inspected, editable, edits):
    """Check native fields, then reuse Pi's exact project, size and read-before-write checks."""
    if not isinstance(action, dict) or len(encode(action)) > 16384:
        return None
    if set(action) == {"answer", "refs"}:
        return pi.approved(action, files, inspected, editable, edits)
    if set(action) != {"name", "arguments"} or not isinstance(action["arguments"], dict):
        return None
    args, name = action["arguments"], action["name"]
    if name == "Glob" and set(args) == {"pattern", "path"} and args["pattern"] == "*":
        check = dict(name="ls", arguments=dict(path=args["path"]))
    elif name == "Read" and set(args) == {"file_path"}:
        check = dict(name="read", arguments=dict(path=args["file_path"]))
    elif (name == "Edit" and set(args) == {"file_path", "old_string", "new_string", "replace_all"}
          and args["replace_all"] is False):
        change = dict(oldText=args["old_string"], newText=args["new_string"])
        check = dict(name="edit", arguments=dict(path=args["file_path"], edits=[change]))
    else:
        return None
    allowed = pi.approved(check, files, inspected, editable, edits)
    if allowed and name == "Edit":
        old, body = args["old_string"], files[allowed[1]]
        if old == args["new_string"] or old not in body or body.find(old) != body.rfind(old):
            return None
    return allowed


def snapshot(files):
    require({entry.name for entry in ROOT.iterdir()} == set(files))
    data = {}
    for name in files:
        path = ROOT / name
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 16384)
        data[name] = path.read_bytes().decode()
    return data


def listing(text, files):
    listed = text.removesuffix("\n").split("\n")
    require(any(sorted(listed) == sorted(prefix + name for name in files) for prefix in ("", "./", "/work/")))


def numbered(text):
    return "\n".join(f"{n}\t{line}" for n, line in enumerate(text.split("\n"), 1))


def visible(body, spec):
    """Keep entire native instructions, user and tool messages, descriptions and schemas."""
    require(body["model"] == spec["model"] and body["stream"] is True)
    tools = body["tools"]
    expected = ["Glob", "Read"] + (["Edit"] if spec["edit"] else [])
    # The same client may add this transport marker in scripts/mcp_messages.py.
    # Preserve it in the native prompt. It has no decoder branch or grant.
    names = [t["name"] for t in tools]
    if "DeferredToolPlaceholder" in names:
        names.remove("DeferredToolPlaceholder")
    require(sorted(names) == sorted(expected))
    native = [t for t in tools if t["name"] in expected]
    require(all(isinstance(t["description"], str) and t["description"] for t in native))
    require(all(t["input_schema"]["type"] == "object" for t in native))
    system = body["system"]
    require((isinstance(system, str) and system) or (isinstance(system, list)
            and any(p.get("type") == "text" and p.get("text") for p in system)))
    history = body["messages"]
    require(isinstance(history, list) and history and all(
        item["role"] in ("system", "assistant", "user") and isinstance(item["content"], (str, list))
        for item in history))
    first = next((item["content"] for item in history if item["role"] == "user"), None)
    require(first == spec["goal"] or (isinstance(first, list)
            and any(p.get("type") == "text" and p.get("text") == spec["goal"] for p in first)))
    return {key: body[key] for key in ("system", "messages", "tools", "tool_choice", "thinking") if key in body}


def decide(request):
    isolated.send(dict(request=request))
    line = sys.stdin.buffer.readline(65538)
    require(line.endswith(b"\n") and len(line) <= 65537)
    return decode(line)


class Exchange(pi.Exchange):
    arm = "claude"

    def __init__(self, spec):
        super().__init__(spec)
        self.expected = dict(spec["files"])
        self.history = []
        self.fault = None

    def confirm(self, history):
        # Bind every prior result to exactly one native tool invocation. Never
        # accept an echoed proposal, a partial read or an unmaterialized edit.
        parts = [(i, msg["role"], p) for i, msg in enumerate(history) if isinstance(msg["content"], list)
                 for p in msg["content"] if p["type"] in ("tool_use", "tool_result")]
        require(len(parts) == 2 * len(self.history))
        for i, (identifier, action, expected) in enumerate(self.history):
            (a, role, use), (b, author, result) = parts[2*i:2*i+2]
            require(b == a+1 and role == "assistant" and author == "user"
                    and use["type"] == "tool_use" and result["type"] == "tool_result"
                    and use["id"] == identifier == result["tool_use_id"] and use["name"] == action["name"]
                    and json.dumps(use["input"], sort_keys=True) == json.dumps(action["arguments"], sort_keys=True)
                    and result.get("is_error", False) is False and isinstance(result["content"], str))
            if action["name"] == "Glob":
                listing(result["content"], self.expected)
            else:
                require(result["content"] == expected)
        require(snapshot(self.expected) == self.expected)
        if self.history:
            call = self.calls[-1]
            require(not call["ack"])
            path = call.get("path")
            if call["op"] == "read":
                self.inspected.add(path)
            elif call["op"] == "edit":
                self.inspected.remove(path)
            observed = proof(self.expected[path]) if path else sha256(encode(sorted(self.expected))).hexdigest()
            call.update(ack=True, observed=observed, project=project(self.expected))

    def reply(self, body, size):
        try:
            return self._reply(body, size)
        except Exception as error:
            # A native protocol change must be diagnosable without disclosing
            # any instructions, tool arguments, generated text or CLI logs.
            if self.fault is None:
                trace = error.__traceback__
                while trace:
                    if trace.tb_frame.f_code.co_filename == __file__:
                        self.fault = trace.tb_lineno
                    trace = trace.tb_next
            self.failed = True
            raise

    def _reply(self, body, size):
        require(not self.failed and not self.auxiliary and self.rendered is None)
        self.status = "invalid_request"
        require(0 < size <= messages.MAX_BODY)
        shown = visible(body, self.spec)
        self.status = "tool_not_confirmed"
        self.confirm(shown["messages"])
        self.status = "decisions"
        require(len(self.calls) < 4)
        prompt = ADAPTER + encode(shown).decode()
        call = dict(op="unreported", ack=False, request_bytes=size, prompt_bytes=len(prompt.encode()),
                    prompt_sha256=proof(prompt), system_sha256=sha256(encode(shown["system"])).hexdigest(),
                    tools_sha256=sha256(encode(shown["tools"])).hexdigest())
        self.calls.append(call)
        self.status = "inference"
        response = decide(dict(prompt=prompt, response_schema=schema(self.spec["edit"]), max_tokens=4096))
        require(set(response) == {"action", "input_tokens", "output_tokens"})
        before, after = response["input_tokens"], response["output_tokens"]
        require(type(before) is type(after) is int and 0 <= before <= 16384 and 0 <= after <= 4096
                and before + after <= 16384 and bool(before) == bool(after))
        action = response["action"]
        self.status = "outside_scope"
        call["op"] = "withheld"
        allowed = approved(action, self.expected, self.inspected, self.spec["edit"], self.edits)
        require(allowed is not None)
        name, path = allowed
        call["op"] = name
        if name == "finish":
            self.rendered = "\n".join([action["answer"], *action["refs"]])
            self.answer = proof(action["answer"])
            self.refs = sha256(encode(action["refs"])).hexdigest()
        else:
            if path:
                call["path"] = path
            expected = None
            if name == "read":
                expected = numbered(self.expected[path])
            if name == "edit":
                args = action["arguments"]
                self.edits += 1
                self.expected[path] = self.expected[path].replace(args["old_string"], args["new_string"], 1)
                expected = edit.MESSAGES["claude"].replace(str(edit.LABEL), "/work/" + path)
            identifier = f"toolu_project_{len(self.calls)}"
            self.history.append((identifier, action, expected))
        events = messages.messages(self.arm, self.rendered)
        events[0]["message"]["id"] = f"msg_project_{len(self.calls)}"
        if not self.rendered:
            events[1]["content_block"].update(name=action["name"], id=identifier)
            events[2]["delta"]["partial_json"] = encode(action["arguments"]).decode()
        events[0]["message"]["usage"]["input_tokens"] = before
        events[-2]["usage"]["output_tokens"] = after
        self.status = "delivery"
        return b"".join(b"event: " + e["type"].encode() + b"\ndata: " + encode(e) + b"\n\n" for e in events)


def arguments(session):
    # read_task_peer opens only the fresh namespace's loopback server and
    # supplies a literal, non-credential fixture key to the isolated client.
    args = messages.arguments(session)
    # The pinned client's --bare mode omits Glob even when selected. Use the
    # normal native prompt in a synthetic profile with no config or hooks.
    args.remove("--bare")
    allowed = "Glob,Read,Edit" if session.spec["edit"] else "Glob,Read"
    for flag, initial, value in (("--tools", "Read", allowed), ("--allowedTools", "Read", allowed),
                                 ("--max-turns", "2", "4")):
        i = args.index(flag) + 1
        require(args[i] == initial)
        args[i] = value
    return args


def delivered(session, code, output, error):
    if session.failed or session.auxiliary or type(code) is not int or code or session.rendered is None:
        return False
    warning = edit.LOG["claude"].replace(b"offline-fixture", session.spec["model"].encode())
    try:
        rows, _ = edit.records(output)
        row, = rows
        return ((not error or error.strip() == warning) and row["type"] == "result"
                and row["subtype"] == "success" and row["is_error"] is False
                and type(row["num_turns"]) is int and row["num_turns"] == len(session.calls)
                and row["result"] == session.rendered and row.get("permission_denials", []) == []
                and all(c["ack"] for c in session.calls[:-1]) and session.calls[-1]["op"] == "finish")
    except (KeyError, ValueError, TypeError, IndexError):
        return False


def run(spec):
    require(__file__ == "/measure" and sys.argv[1:] == ["/app/claude"] and Path.cwd() == ROOT)
    files = spec["files"]
    require(type(spec["edit"]) is bool and len(files) == 3
            and all(re.fullmatch(r"[a-z_]+\.(py|js|ts)", f) for f in files)
            and bool(os.statvfs(ROOT).f_flag & os.ST_RDONLY) is not spec["edit"])
    if spec["edit"]:
        for name, text in files.items():
            with (ROOT / name).open("xb") as out:
                out.write(text.encode())
    require(snapshot(files) == files)
    session = Exchange(spec)
    messages.PROMPT, messages.MODEL = spec["goal"], spec["model"]
    command = ["/app/claude", *arguments(session)]
    start = time.monotonic()
    try:
        code, output, error = isolated.launch(command, start + 240)
    except (TimeoutError, subprocess.TimeoutExpired):
        code, output, error = None, b"", b""
        session.status = "deadline"
    wall = round((time.monotonic() - start) * 1e6)
    observed = snapshot(files)
    if delivered(session, code, output, error) and observed == session.expected:
        session.status = "delivered"
    elif session.status == "delivery" and len(session.calls) == 4 and session.rendered is None:
        session.status = "decisions"
    result = dict(status=session.status, auxiliary=session.auxiliary, exit=code,
                  answer=session.answer, refs=session.refs, seen=sorted(session.inspected), project=project(observed),
                  stdout_bytes=len(output), stderr_bytes=len(error), calls=session.calls, wall_us=wall,
                  child_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    if session.fault is not None:
        result["fault_line"] = session.fault
    isolated.send(dict(result=result))


if __name__ == "__main__":
    os.umask(0o077)
    run(decode(Path("/test.json").read_bytes()))

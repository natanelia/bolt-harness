"""Namespace side of the fixed, offline Pi transfer test. Not a general endpoint."""
from hashlib import sha256
import os
from pathlib import Path
import resource
import sys
import time

if __name__ == "__main__":
    if __file__ != "/measure" or Path.cwd() != Path("/work") or os.environ.get("PI_OFFLINE") != "1":
        raise SystemExit("Use scripts/local_pi_transfer.py.")
    sys.path.insert(0, "/fixture")

import local_worker as isolated
import read_task_peer as messages
from read_task_peer import decode, encode, require

ROOT = Path("/work")
ADAPTER = (
    "Local Messages adapter. Follow the supplied instructions and conversation. Return one JSON action. "
    'Tool calls use {"action":{"name":"<tool>","arguments":{...}}}. For ls use path ".". '
    "Only list the project, read a project file in full or edit a previously read file if edits are enabled. "
    'To reply use {"action":{"answer":"<text>","refs":["<relative path>:<line number>"]}}. '
    "Use refs=[] if citations are unnecessary. The reply is displayed as your exact answer followed by "
    "each citation on its own line. The JSON below is the Messages request.\n"
)


def schema(edit):
    obj = isolated.obj
    text = dict(type="string")
    choices = [obj(name=dict(type="string", enum=["ls", "read"]), arguments=obj(path=text))]
    if edit:
        edits = dict(type="array", items=obj(oldText=text, newText=text))
        choices.append(obj(name=dict(type="string", enum=["edit"]), arguments=obj(path=text, edits=edits)))
    choices.append(obj(answer=text, refs=dict(type="array", items=text)))
    return obj(action=dict(anyOf=choices))


def proof(text):
    return sha256(text.encode()).hexdigest()


def project(files):
    return sha256(encode(dict(sorted(files.items())))).hexdigest()


def approved(action, files, inspected, editable, edits):
    """Only return a fixed action class and one of the existing, generated paths."""
    if not isinstance(action, dict) or len(encode(action)) > 16384:
        return None
    if set(action) == {"answer", "refs"}:
        answer, refs = action["answer"], action["refs"]
        if (isinstance(answer, str) and 0 < len(answer.encode()) <= 4096
                and isinstance(refs, list) and len(refs) <= 8
                and all(isinstance(r, str) and 0 < len(r.encode()) <= 256 for r in refs)):
            return "finish", None
        return None
    if set(action) != {"name", "arguments"} or not isinstance(action["arguments"], dict):
        return None
    args = action["arguments"]
    if set(args) != ({"path", "edits"} if action["name"] == "edit" else {"path"}):
        return None
    path = args["path"]
    if action["name"] == "ls" and path in (".", "./", "/work", "/work/"):
        return "ls", None
    matches = [name for name in files if path in (name, "./"+name, "/work/"+name)]
    if len(matches) != 1:
        return None
    name, = matches
    if action["name"] == "read":
        return "read", name
    if (action["name"] == "edit" and editable and name in inspected and edits < 2
            and isinstance(args["edits"], list) and 1 <= len(args["edits"]) <= 8
            and all(isinstance(item, dict) and set(item) == {"oldText", "newText"} and item["oldText"]
                    and all(isinstance(s, str) and "\0" not in s and len(s.encode()) <= 4096
                            for s in item.values()) for item in args["edits"])):
        return "edit", name
    return None


class Exchange:
    arm = "pi"
    failed = False
    auxiliary = 0
    status = "no_request"

    def __init__(self, spec):
        self.spec = spec
        self.calls, self.inspected = [], set()
        self.last = self.rendered = self.answer = self.refs = None
        self.edits = 0

    def confirm(self, body):
        name, path, tool, args = self.last
        parts = [p for message in body["messages"] if isinstance(message["content"], list)
                 for p in message["content"] if p["type"] in ("tool_use", "tool_result")]
        use, result = parts[-2:]
        require(use["id"] == result["tool_use_id"] == tool and use["name"] == name
                and use["input"] == args and not result.get("is_error", False))
        if name == "read":
            data = (ROOT/path).read_bytes().decode()
            require(result["content"] == data)
            self.inspected.add(path)
        elif name == "edit":
            self.inspected.discard(path)
        self.calls[-1]["ack"] = True

    def reply(self, body, size):
        require(not self.failed and not self.auxiliary and self.rendered is None)
        self.status = "invalid_request"
        require(body["model"] == messages.MODEL and body["stream"] is True and isinstance(body["messages"], list)
                and {tool["name"] for tool in body["tools"]} == ({"read", "ls", "edit"} if self.spec["edit"]
                                                                else {"read", "ls"})
                and self.spec["goal"] in str(body["messages"]).replace("\\n", "\n"))
        if self.last:
            self.status = "tool_not_confirmed"
            self.confirm(body)
        self.status = "decisions"
        require(len(self.calls) < 4)
        visible = {k: body[k] for k in ("system", "messages", "tools", "tool_choice", "thinking") if k in body}
        prompt = ADAPTER + encode(visible).decode()
        self.status = "inference"
        isolated.send(dict(request=dict(prompt=prompt, response_schema=schema(self.spec["edit"]),
                                        max_tokens=4096)))
        line = sys.stdin.buffer.readline(65538)
        require(line.endswith(b"\n") and len(line) <= 65537)
        result = decode(line)
        if "action" not in result:
            raise ValueError
        action = result["action"]
        allowed = approved(action, self.spec["files"], self.inspected, self.spec["edit"], self.edits)
        call = dict(op="withheld", request_bytes=size, ack=False)
        self.calls.append(call)
        self.status = "outside_scope"
        require(allowed is not None)
        name, path = allowed
        call["op"] = name
        self.status = "reply"
        if name == "finish":
            self.rendered = "\n".join([action["answer"], *action["refs"]])
            self.answer = proof(action["answer"])
            self.refs = sha256(encode(action["refs"])).hexdigest()
            events = messages.messages("pi", self.rendered)
        else:
            if path is not None:
                source = ROOT/path
                require(source.is_file() and not source.is_symlink() and source.stat().st_nlink == 1)
                call["path"] = path
            self.edits += int(name == "edit")
            tool = f"toolu_example_{len(self.calls)}"
            self.last = (name, path, tool, action["arguments"])
            events = messages.messages("pi", None)
            events[1]["content_block"].update(name=name, id=tool)
            events[2]["delta"].update(partial_json=encode(action["arguments"]).decode())
        events[0]["message"]["usage"].update(input_tokens=result["input_tokens"])
        events[-2]["usage"].update(output_tokens=result["output_tokens"])
        self.status = "delivery"
        return b"".join(b"event: "+e["type"].encode()+b"\ndata: "+encode(e)+b"\n\n" for e in events)


def run(spec, command):
    files = spec["files"]
    require(len(files) == 3 and all(f.isascii() and "/" not in f and not f.startswith(".") for f in files))
    if spec["edit"]:
        for name, text in files.items():
            with (ROOT/name).open("xb") as out:
                out.write(text.encode())
    require({p.name: p.read_bytes().decode() for p in ROOT.iterdir()} == files)
    session = Exchange(spec)
    messages.PROMPT = spec["goal"]
    messages.MODEL = spec["model"]
    args = messages.arguments(session)
    args[args.index("--tools")+1] = "ls,read,edit" if spec["edit"] else "ls,read"
    info = Path("/home/bench/.pi/agent/models.json")
    provider = decode(info.read_bytes())
    provider["providers"]["fixture"]["models"][0]["contextWindow"] = 16384
    info.write_bytes(encode(provider))
    start = time.monotonic()
    try:
        code, output, error = isolated.launch([*command, *args], start + 240)
    except TimeoutError:
        code, output, error = None, b"", b""
        session.status = "deadline"
    wall = round((time.monotonic()-start)*1e6)
    observed = {p.name: p.read_bytes().decode() for p in ROOT.iterdir()
                if p.is_file() and not p.is_symlink() and p.stat().st_nlink == 1}
    require(set(observed) == set(files) == {p.name for p in ROOT.iterdir()})
    delivered = (not session.failed and not session.auxiliary and code == 0 and session.rendered is not None
                 and output == session.rendered.encode()+b"\n")
    result = dict(status="delivered" if delivered else session.status, auxiliary=session.auxiliary, exit=code,
                  answer=session.answer, refs=session.refs, seen=sorted(session.inspected), project=project(observed),
                  stdout_bytes=len(output), stderr_bytes=len(error), calls=session.calls, wall_us=wall,
                  child_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    isolated.send(dict(result=result))


if __name__ == "__main__":
    require(sys.argv[1:] == ["/app/node", "/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"])
    run(decode(Path("/test.json").read_bytes()), sys.argv[1:])

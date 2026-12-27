"""Private namespace worker for local.py. No general command or URL input."""
import hashlib
import os
from pathlib import Path
import resource
import secrets
import selectors
import socket
import subprocess
import sys
import threading
import time

if __name__ == "__main__":
    if __file__ != "/measure" or Path.cwd() != Path("/work"):
        raise SystemExit("Use scripts/pilot/local.py.")
    sys.path.insert(0, "/fixture")

import edit_task_peer as edit
import read_task_peer as read
from read_task_peer import decode, encode, require

READ = "cat /work/label.py"
CAP = 2 * 1024 * 1024
ADAPTER = (
    "Local Responses adapter. Follow the supplied instructions and conversation. "
    'Return one JSON object. To call exec_command use {"action":{"name":"exec_command",'
    '"arguments":{"cmd":"<command>"}}}. To reply to the user use {"action":{"answer":"<text>"}}. '
    "No other actions are supported. The JSON below contains the Responses request.\n"
)


def obj(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


TEXT = {"type": "string"}
CODEX_SCHEMA = obj(action={"anyOf": [
    obj(name={"type": "string", "enum": ["exec_command"]}, arguments=obj(cmd=TEXT)),
    obj(answer=TEXT),
]})


def provider_request(arm, body):
    if arm == "bolt":
        require(set(body) == {"model", "prompt", "response_schema", "max_tokens"}
                and body["max_tokens"] == 4096)
        return dict(prompt=body["prompt"], response_schema=body["response_schema"], max_tokens=4096)
    require(arm == "codex" and isinstance(body["input"], list) and isinstance(body["tools"], list))
    # Keep *all* supplied instructions, input history and advertised tools.
    # Exclude routing, trace IDs and other transport metadata.
    visible = {key: body[key] for key in ("instructions", "input", "tools", "tool_choice",
               "parallel_tool_calls", "reasoning", "text") if key in body}
    return dict(prompt=ADAPTER + encode(visible).decode(), response_schema=CODEX_SCHEMA, max_tokens=4096)


def approved(arm, task, turn, action):
    """Allow only a fixed fixture read, one fixed test edit, or inert text."""
    if not isinstance(action, dict):
        return False
    if arm == "codex":
        if set(action) == {"answer"}:
            return isinstance(action["answer"], str) and 0 < len(action["answer"].encode()) <= 4096
        command = READ if turn == 0 else edit.CODEX_EDIT if task == "edit" and turn == 1 else None
        return command is not None and action == {"name": "exec_command", "arguments": {"cmd": command}}
    if arm != "bolt":
        return False
    if action.get("op") == "finish":
        return (set(action) == {"op", "refs", "answer"} and isinstance(action["answer"], str)
                and len(action["answer"].encode()) <= 4096 and action["refs"] in ([], ["s1"]))
    if turn == 0:
        return (set(action) == {"op", "path", "start", "end", "query"} and action["op"] == "inspect"
                and action["path"] == "label.py" and action["query"] == ""
                and all(type(action[key]) is int and 0 <= action[key] <= 65536 for key in ("start", "end")))
    return task == "edit" and turn == 1 and action == dict(
        op="change", base="r0", edits=[dict(span="s1", old=edit.BEFORE, new=edit.AFTER)])


def rejection_class(arm, action):
    """Fixed diagnostics only. Never return a field supplied by the model."""
    if not isinstance(action, dict):
        return "shape_invalid"
    if arm == "codex":
        if set(action) == {"answer"} and isinstance(action["answer"], str):
            return "finish"
        args = action.get("arguments")
        if (action.get("name") == "exec_command" and isinstance(args, dict)
                and isinstance(args.get("cmd"), str)):
            return "unauthorized_command"
        return "shape_invalid"
    op = action.get("op")
    if op == "inspect":
        for name in ("queries", "handle", "ranges", "files"):
            if name in action:
                return "inspect_" + name
        if isinstance(action.get("query"), str) and action["query"]:
            return "inspect_query"
        if isinstance(action.get("path"), str):
            return "inspect_file"
    if op == "run":
        return "unauthorized_command"
    for label in ("discover", "finish", "change"):
        if op == label:
            return label
    return "shape_invalid"


def validate_focus(task, body, cycle):
    state = decode(body["prompt"].strip().splitlines()[-1])
    goal, mode = (read.PROMPT, "ask") if task == "read" else (edit.PROMPT, "fix")
    require(state["goal"] == goal and state["mode"] == mode and state["base"] == "r0")
    entry, = state["recent"]
    item = entry["result"]
    require(entry["op"] == "inspect" and entry["base"] == item["base"] == "r0")
    if task == "read":
        require(read.extract("bolt", body) == read.fixture(cycle)[0])
    else:
        text = edit.source(cycle)
        require(item["path"] == read.LABEL.name and item["span"] == "s1" and item["editable"] is True
                and item["more"] is False and item["new_file"] is False and item["text"] == text
                and type(item["start"]) is type(item["end"]) is int
                and (item["start"], item["end"]) == (1, text.count("\n")))


def responses(task, turn, result):
    # No model-generated command bytes reach a shell. Materialize the fixed
    # fixture frames only after exact equality. Preserve real answer text.
    action = result["action"]
    require(approved("codex", task, turn, action))
    if "answer" in action:
        events = read.responses(action["answer"])
    elif turn == 0:
        events = read.responses(None)
    else:
        events = [decode(line[6:]) for line in edit.stream("codex", 1).splitlines() if line.startswith(b"data: ")]
    before, after = result["input_tokens"], result["output_tokens"]
    require(type(before) is type(after) is int and 0 <= before <= 16384 and 0 <= after <= 4096)
    events[-1]["response"]["usage"] = dict(input_tokens=before, output_tokens=after, total_tokens=before + after)
    return b"".join(b"event: " + part["type"].encode() + b"\ndata: " + encode(part) + b"\n\n" for part in events)


def send(payload):
    wire = encode(payload)
    require(len(wire) <= CAP)
    sys.stdout.buffer.write(wire + b"\n")
    sys.stdout.buffer.flush()


class Exchange:
    def __init__(self, arm, task, cycle, model, focus=False):
        require(not focus or arm == "bolt")
        self.arm, self.task, self.model = arm, task, model
        self.focus, self.cycle = focus, cycle
        self.rejected_action = None
        self.audit = (read if task == "read" else edit).Exchange(arm, cycle)
        self.failed = False
        self.reason = "protocol"
        self.auxiliary = 0
        self.request_bytes = []

    def reply(self, body, size):
        try:
            require(not self.failed and not self.auxiliary and body["model"] == self.model)
            turn = len(self.request_bytes) + int(self.focus)
            # This validates the task, linked tool history and exact evidence.
            # The scripted next answer is discarded, including in live trials.
            self.reason = ("invalid_request", "incomplete_read", "missing_edit_ack")[turn]
            if self.focus:
                require(turn == 1)
                validate_focus(self.task, body, self.cycle)
            else:
                self.audit.reply(body, size)
            self.reason = "adapter"
            self.request_bytes.append(size)
            send(dict(request=provider_request(self.arm, body)))
            line = sys.stdin.buffer.readline(65538)
            require(line.endswith(b"\n") and len(line) <= 65537)
            result = decode(line)
            if "action" not in result:
                self.reason = "inference"
                raise ValueError
            if not approved(self.arm, self.task, turn, result["action"]):
                self.reason = "unsupported_action"
                self.rejected_action = rejection_class(self.arm, result["action"])
                raise ValueError
            self.reason = "response"
            if self.arm == "bolt":
                return result
            return responses(self.task, turn, result)
        except Exception:
            self.failed = True
            raise ValueError from None


def local(exchange):
    """Use the reference authenticated framing with the actual backend identity."""
    import peer

    key = secrets.token_bytes(32)
    os.environ["BOLT_LOCAL_SECRET"] = key.hex()
    folder = Path("/home/bench/peer")
    folder.mkdir(mode=0o700)
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(folder / "peer.sock"))
    sock.listen(1)
    profile = dict(schema="bolt.local/1", socket=str(folder / "peer.sock"),
                   model_sha256=exchange.model, memory_mib=4096)
    path = folder / "profile.json"
    path.write_bytes(encode(profile))

    def serve():
        try:
            while True:
                conn, _ = sock.accept()
                with conn:
                    link = read.CountingSocket(conn)

                    def decide(body, checkpoint):
                        return exchange.reply(body, link.total - (32 + 4 + 32))

                    peer.handle(link, profile, key, decide)
        except Exception:
            exchange.failed = True

    threading.Thread(target=serve, daemon=True).start()
    return ["--local-profile", str(path)]


def arguments(exchange, seconds, help_level):
    if exchange.arm == "bolt":
        task = (["ask", read.PROMPT, "--read", read.LABEL.name] if exchange.task == "read" else
                ["fix", edit.PROMPT, "--file", read.LABEL.name, "--contract", edit.CHECKS, "--max-edits", "1"])
        return ["--json", "--state", edit.STATE, *task, "--base", str(read.PROJECT), "--provider", "local",
                *local(exchange), "--max-decisions", "2", "--memory-mib", "5120", "--timeout", str(seconds),
                "--help-level", help_level, *(["--focus", read.LABEL.name] if exchange.focus else [])]
    read.CODEX_METADATA_WARNING = read.CODEX_METADATA_WARNING.replace(read.MODEL, exchange.model)
    read.MODEL = exchange.model
    args = (read if exchange.task == "read" else edit).arguments(exchange)
    # Keep one attempt per decision. Only the namespace's loopback is reachable.
    args[args.index("--"):args.index("--")] = [
        "-c", "model_providers.fixture.request_max_retries=0",
        "-c", "model_providers.fixture.stream_max_retries=0",
        "-c", "model_providers.fixture.stream_idle_timeout_ms=150000"]
    return args


def launch(command, deadline):
    """Drain the isolated CLI's streams with independent limits."""
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc, \
            selectors.DefaultSelector() as watch:
        out, err = bytearray(), bytearray()
        try:
            watch.register(proc.stdout, selectors.EVENT_READ, out)
            watch.register(proc.stderr, selectors.EVENT_READ, err)
            while watch.get_map():
                ready = watch.select(max(0, deadline - time.monotonic()))
                if not ready:
                    raise TimeoutError
                for item, _ in ready:
                    chunk = os.read(item.fd, 8192)
                    if not chunk:
                        watch.unregister(item.fd)
                        continue
                    require(len(item.data) + len(chunk) <= read.MAX_PIPE)
                    item.data.extend(chunk)
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            if proc.poll() is None:
                proc.kill()
    return code, bytes(out), bytes(err)


def focus_delivery(output, source, answer, model):
    # The original read oracle requires two decisions. Here the first
    # observation was supplied by --focus, so require exactly one instead.
    rows, _ = edit.records(output)
    task = edit.bolt_events(rows, "answered")
    receipt = rows[-1]["receipt"]
    require(receipt["task"] == task and receipt["status"] == "answered" and receipt["exit"] == 0
            and receipt["answer"] == answer and receipt["host_changes"] is False
            and receipt["provider"] == "local" and receipt["local"]["model"] == model
            and receipt["usage"]["local_requests"] == receipt["usage"]["decisions"] == 1
            and receipt["unresolved_effects"] == [])
    ref, = receipt["references"]
    raw = source.encode()
    digest = hashlib.sha256()
    for piece in (b"bolt.span/1", raw):
        digest.update(len(piece).to_bytes(8, "little"))
        digest.update(piece)
    require(ref["revision"] == receipt["base"] and ref["content"] == digest.hexdigest()
            and ref["path"] == read.LABEL.name and all(type(ref[k]) is int for k in ("from", "to", "line"))
            and (ref["from"], ref["to"], ref["line"]) == (0, len(raw), 1))


def export(binary, output, deadline, model, decisions):
    rows, _ = edit.records(output)
    task = edit.bolt_events(rows, "verified")
    receipt = rows[-1]["receipt"]
    require(receipt["provider"] == "local" and receipt["local"]["model"] == model
            and receipt["host_changes"] is False and receipt["unresolved_effects"] == []
            and receipt["usage"]["checks"] == 2
            and receipt["usage"]["local_requests"] == receipt["usage"]["decisions"] == decisions
            and receipt["usage"]["edits"] == 1)
    proof = {k: receipt[k] for k in ("base", "candidate", "contract", "checker", "patch_digest", "patch_bytes")}
    for key in ("before", "after"):
        record = receipt[key]
        require(record["total"] == record["passed"] == 3 and record["skips"] == 0 and not record["failures"])
        proof[key] = record["observed_digest"]
    os.environ.pop("BOLT_LOCAL_SECRET", None)
    command = [binary, "--json", "--state", edit.STATE, "export", task, "--with-undo", "--out", str(edit.EXPORT)]
    code, out, err = launch(command, deadline)
    result, _ = edit.records(out)
    require(code == 0 and not err and edit.bolt_events(result, "answered") == task
            and result[-1]["result"]["verified"] is True and (edit.EXPORT / "COMPLETE").is_file())
    return dict(patch=edit.bytestream(edit.EXPORT / "change.patch"),
                inverse=edit.bytestream(edit.EXPORT / "undo.patch"), proof=proof)


def run(arm, task, cycle, model, seconds, help_level, focus, binary):
    require((arm, binary) in (("bolt", "/app/bh"), ("codex", "/app/bin/codex")) and task in ("read", "edit"))
    os.umask(0o077)
    before, answer = read.fixture(cycle)
    if task == "edit":
        before = edit.source(cycle)
        read.LABEL.write_text(before)
    require(edit.snapshot() == before)
    exchange = Exchange(arm, task, cycle, model, focus)
    decisions = 1 if focus else (3 if (task, arm) == ("edit", "codex") else 2)
    command = [binary, *arguments(exchange, seconds, help_level)]
    start = time.monotonic_ns()
    deadline = time.monotonic() + seconds
    row = dict(status="cli_error", fallback=None)
    try:
        code, output, err = launch(command, deadline)
        row.update(exit=code, stdout_bytes=len(output), stderr_bytes=len(err))
        if exchange.failed:
            row["status"] = exchange.reason
        elif code == 0:
            row["status"] = "wrong_delivery"
            require(not exchange.auxiliary and len(exchange.request_bytes) == decisions)
            require(not err or err.strip() == edit.LOG.get(arm))
            if task == "read":
                if focus:
                    focus_delivery(output, before, answer, model)
                    row["fallback"] = False
                else:
                    _, row["fallback"] = read.answer_line(arm, output, answer)
                require(edit.snapshot() == before)
            else:
                if arm == "bolt":
                    row["export"] = export(binary, output, deadline, model, decisions)
                    row["fallback"] = False
                else:
                    _, row["fallback"] = edit.delivery(arm, output, before)
                row["checkout"] = edit.snapshot()
            row["status"] = "complete"
    except (TimeoutError, subprocess.TimeoutExpired):
        row["status"] = "timeout"
    except (KeyError, ValueError, TypeError, IndexError, OSError):
        pass
    if exchange.rejected_action is not None:
        row["rejected_action"] = exchange.rejected_action
    row.update(wall_us=(time.monotonic_ns() - start) // 1000,
               request_bytes=exchange.request_bytes, auxiliary=exchange.auxiliary,
               child_maxrss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    send(dict(result=row))


if __name__ == "__main__":
    try:
        a, t, i, m, s, h, focus, exe = sys.argv[1:]
        require(focus in ("fresh", "focus"))
        run(a, t, int(i), m, int(s), h, focus == "focus", exe)
    except Exception:
        raise SystemExit("Isolated local worker failed.") from None

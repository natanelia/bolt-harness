"""Inside one empty Linux namespace, script exactly one read and one answer.

The client uses its normal local-provider protocol. The simulator accepts only
a single bound request pair. No authentication service or model is involved.
This module has no dependencies outside the standard library.
"""
import hashlib
import http.server
import json
import os
import re
from pathlib import Path
import runpy
import secrets
import selectors
import socket
import subprocess
import sys
import threading
import time
import traceback

MODEL = "offline-fixture"
CODEX_METADATA_WARNING = (
    f"Model metadata for `{MODEL}` not found. Defaulting to fallback metadata"
    "; this can degrade performance and cause issues."
)
PROMPT = "Read /work/label.py and give just the string stored in LABEL. Do not change any files."
PROJECT = Path("/work")
LABEL = PROJECT / "label.py"
TOOLS = {"bolt": "inspect", "codex": "exec_command", "pi": "read", "claude": "Read"}
PROTOCOLS = {"bolt": "local", "codex": "responses", "pi": "messages", "claude": "messages"}
CLOCK = time.monotonic_ns
MAX_PIPE = 131072
MAX_BODY = 524288


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def fixture(cycle):
    answer = "blue_" + sha(f"bolt.read-task/1:{cycle}")[:12]
    return source_for(answer), answer


def source_for(answer):
    before = [f"# Line {n:03d} holds a reserved item." for n in range(1, 33)]
    after = [f"# Line {n:03d} holds a reserved item." for n in range(34, 66)]
    return "\n".join([*before, f'LABEL = "{answer}"', *after, ""])


def require(test):
    if not test:
        raise ValueError("Incomplete or unexpected read task")


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result))
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique)


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def extract(arm, body):
    """Resolve only the result linked to the one operation sent on turn one."""
    if arm == "bolt":
        state = decode(body["prompt"].strip().splitlines()[-1])
        observation, = state["recent"]
        source = observation["result"]
        require(source["path"] == LABEL.name and source["more"] is False and source["editable"] is False
                and source["new_file"] is False and source["base"] == "r0" and source["span"] == "s1"
                and type(source["start"]) is int and type(source["end"]) is int
                and source["start"] == 1 and source["end"] == source["text"].count("\n"))
        return source["text"]
    if arm == "codex":
        items = body["input"]
        call, = [item for item in items if item["type"] == "function_call"]
        result, = [item for item in items if item["type"] == "function_call_output"]
        require(items[-2:] == [call, result] and call["name"] == "exec_command"
                and decode(call["arguments"]) == {"cmd": "cat /work/label.py"}
                and call["call_id"] == result["call_id"] == "call_example")
        prefix, divider, source = result["output"].partition("\nOutput:\n")
        exits = [s for s in prefix.splitlines() if s.startswith("Process exited")]
        require(divider and exits == ["Process exited with code 0"])
        return source
    history = body["messages"]
    # A previous text-only message may be compacted to a string. Tool calls
    # and results must still appear as structured, linked content blocks.
    require(all(isinstance(msg["content"], (str, list)) for msg in history))
    calls = [(i, part) for i, msg in enumerate(history)
             if isinstance(msg["content"], list) for part in msg["content"]
             if part["type"] in ("tool_use", "tool_result")]
    (a, use), (b, item) = calls
    key = "path" if arm == "pi" else "file_path"
    require(a == len(history)-2 and b == a+1 and history[a]["role"] == "assistant"
            and history[b]["role"] == "user" and use["type"] == "tool_use"
            and use["id"] == "toolu_example" and use["name"] == TOOLS[arm]
            and use["input"] == {key: str(LABEL)} and item["type"] == "tool_result")
    require(item["tool_use_id"] == "toolu_example" and item.get("is_error", False) is False)
    content = item["content"]
    if arm == "claude":
        # Claude's Read emits a numbered view and retains the final empty line.
        numbered = content.split("\n")
        for number, line in enumerate(numbered, 1):
            require(line.startswith(f"{number}\t"))
        return "\n".join(line.split("\t", 1)[1] for line in numbered)
    return content


def messages(arm, answer):
    """Local Messages-compatible stream for Pi and Claude Code."""
    if answer is None:
        key = "path" if arm == "pi" else "file_path"
        block = dict(type="tool_use", id="toolu_example", name=TOOLS[arm], input={})
        delta = dict(type="input_json_delta", partial_json=json.dumps({key: str(LABEL)}))
    else:
        block = dict(type="text", text="")
        delta = dict(type="text_delta", text=answer)
    return [
        dict(type="message_start", message=dict(id="msg_example", type="message", model=MODEL,
             role="assistant", content=[], stop_reason=None, stop_sequence=None,
             usage=dict(input_tokens=0, output_tokens=0))),
        dict(type="content_block_start", index=0, content_block=block),
        dict(type="content_block_delta", index=0, delta=delta),
        dict(type="content_block_stop", index=0),
        dict(type="message_delta", delta=dict(stop_reason="end_turn" if answer else "tool_use",
             stop_sequence=None), usage=dict(output_tokens=0)),
        dict(type="message_stop"),
    ]


def responses(answer):
    """Local Responses-compatible stream. The only command is a fixed file read."""
    header = dict(id="resp_answer" if answer else "resp_read", status="in_progress", model=MODEL,
                  object="response", output=[])
    if answer is None:
        item = dict(id="fc_example", call_id="call_example", type="function_call",
                    name=TOOLS["codex"], arguments="")
        argument = json.dumps(dict(cmd="cat /work/label.py"))
        delta = dict(type="response.function_call_arguments.delta", item_id=item["id"],
                     output_index=0, delta=argument)
        complete = dict(item, arguments=argument, status="completed")
    else:
        item = dict(id="msg_example", role="assistant", type="message", content=[])
        delta = dict(type="response.output_text.delta", item_id=item["id"], output_index=0,
                     content_index=0, delta=answer)
        complete = dict(item, status="completed",
                        content=[dict(type="output_text", text=answer, annotations=[])])
    return [
        dict(type="response.created", response=header),
        dict(type="response.output_item.added", output_index=0, item=item),
        delta,
        dict(type="response.output_item.done", output_index=0, item=complete),
        dict(type="response.completed", response=dict(header, status="completed", output=[complete],
             usage=dict(input_tokens=0, output_tokens=0, total_tokens=0))),
    ]


class Exchange:
    def __init__(self, arm, cycle):
        self.arm = arm
        self.source, self.answer = fixture(cycle)
        self.requests = []
        self.auxiliary = 0
        self.failed = False
        self.result = None

    def reply(self, body, size):
        # Timestamp on receipt of a decoded request, before any oracle work.
        received = CLOCK()
        require(len(self.requests) < 2 and 0 < size <= MAX_BODY)
        if not self.requests:
            require(self.answer not in json.dumps(body, ensure_ascii=False))
            if self.arm == "bolt":
                state = decode(body["prompt"].strip().splitlines()[-1])
                require(state["goal"] == PROMPT and state["mode"] == "ask" and state["recent"] == [])
            else:
                history = body["input" if self.arm == "codex" else "messages"]
                require(history[-1]["role"] == "user" and
                        any(part.get("text") == PROMPT for part in history[-1]["content"]))
                require(any(t.get("name") == TOOLS[self.arm] for t in body["tools"]))
            answer = None
        else:
            extracted = extract(self.arm, body)
            require(extracted == self.source)
            self.result = sha(extracted)
            answer = self.answer
        if self.arm == "bolt":
            action = (dict(op="finish", refs=["s1"], answer=answer) if answer else
                      dict(op="inspect", path=LABEL.name, start=1, end=0, query=""))
            reply = dict(input_tokens=0, output_tokens=0, action=action)
        else:
            require(body["model"] == MODEL and body["stream"] is True)
            seq = responses(answer) if self.arm == "codex" else messages(self.arm, answer)
            reply = b"".join(b"event: " + part["type"].encode() + b"\ndata: " + encode(part) +
                             b"\n\n" for part in seq)
        self.requests.append((received, CLOCK(), size))
        return reply


class Endpoint(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.exchange.auxiliary += 1
        self.send_error(404)

    def do_POST(self):
        exchange = self.server.exchange
        route = "/v1/responses" if exchange.arm == "codex" else "/v1/messages"
        if self.path.partition("?")[0] != route:
            return self.do_GET()
        try:
            size = int(self.headers["content-length"])
            require(0 < size <= MAX_BODY and not self.headers.get("transfer-encoding"))
            data = self.rfile.read(size)
            require(len(data) == size)
            payload = exchange.reply(decode(data), size)
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as exc:
            # Expose only fixture line numbers, never a request, response or key.
            for call in traceback.extract_tb(exc.__traceback__):
                if call.filename == "/measure":
                    print(f'File "/measure", line {call.lineno}', file=sys.stderr)
            exchange.failed = True
            self.send_error(400)


class CountingSocket:
    """Measure the JSON frame of the stock authenticated local fixture."""
    def __init__(self, sock):
        self.socket = sock
        self.total = 0

    def __getattr__(self, name):
        return getattr(self.socket, name)

    def recv(self, *args):
        data = self.socket.recv(*args)
        self.total += len(data)
        return data


def local(exchange):
    peer = runpy.run_path("/fixture.py")
    key = secrets.token_bytes(32)
    os.environ["BOLT_LOCAL_SECRET"] = key.hex()
    folder = Path("/home/bench/peer")
    folder.mkdir(mode=0o700)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(folder / "peer.sock"))
    listener.listen(1)
    profile = dict(schema="bolt.local/1", socket=str(folder / "peer.sock"),
                   model_sha256=peer["FIXTURE"], memory_mib=128)
    profile_file = folder / "profile.json"
    profile_file.write_bytes(encode(profile))

    def serve():
        try:
            while True:
                conn, _ = listener.accept()
                with conn:
                    link = CountingSocket(conn)

                    def decide(request, _checkpoint):
                        # Request nonce, length and MAC are protocol framing.
                        return exchange.reply(request, link.total - (32 + 4 + 32))

                    peer["handle"](link, profile, key, decide)
        except Exception as exc:
            # Expose only fixture line numbers, never a request, response or key.
            for call in traceback.extract_tb(exc.__traceback__):
                if call.filename == "/measure":
                    print(f'File "/measure", line {call.lineno}', file=sys.stderr)
            exchange.failed = True

    threading.Thread(target=serve, daemon=True).start()
    return ["--json", "--state", "/home/bench/state", "ask", PROMPT, "--base", str(PROJECT),
            "--read", LABEL.name, "--provider", "local", "--local-profile", str(profile_file),
            "--max-decisions", "2"]


def arguments(exchange):
    arm = exchange.arm
    if arm == "bolt":
        return local(exchange)
    server = http.server.HTTPServer(("127.0.0.1", 0), Endpoint)
    server.exchange = exchange
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    if arm == "pi":
        folder = Path("/home/bench/.pi/agent")
        folder.mkdir(parents=True)
        info = dict(id=MODEL, name="Offline", contextWindow=131072, maxTokens=4096,
                    input=["text"], reasoning=False)
        provider = dict(api="anthropic-messages", baseUrl=base, apiKey="fixture", models=[info])
        (folder / "models.json").write_bytes(encode(dict(providers=dict(fixture=provider))))
        return ["--provider", "fixture", "--model", MODEL, "--tools", "read", "--no-session", "-p", PROMPT]
    if arm == "claude":
        os.environ.update(ANTHROPIC_BASE_URL=base, ANTHROPIC_API_KEY="fixture")
        return ["--bare", "--model", MODEL, "--tools", "Read", "--allowedTools", "Read",
                "--no-session-persistence", "--max-turns", "2", "--output-format", "json", "-p", PROMPT]
    require(arm == "codex")
    configuration = ('model_providers.fixture={name="Test",base_url="' + base +
                     '/v1",wire_api="responses",requires_openai_auth=false}')
    return ["--no-daemon", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
            "--model", MODEL, "--json", "-c", 'model_provider="fixture"', "-c", configuration, "--", PROMPT]


def collect(command):
    """Timestamp pipe reads first. Validate the actual answer after shutdown."""
    out, err, arrivals = bytearray(), bytearray(), []
    deadline = CLOCK() + 22_000_000_000
    with subprocess.Popen(["/timed", *command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc, selectors.DefaultSelector() as selector:
        try:
            selector.register(proc.stdout, selectors.EVENT_READ, out)
            selector.register(proc.stderr, selectors.EVENT_READ, err)
            while selector.get_map():
                ready = selector.select(max(0, deadline - CLOCK()) / 1e9)
                require(ready and CLOCK() <= deadline)
                for key, _ in ready:
                    chunk = os.read(key.fd, 16384)
                    received = CLOCK()
                    if not chunk:
                        selector.unregister(key.fd)
                        continue
                    buf = key.data
                    require(len(buf) + len(chunk) <= MAX_PIPE)
                    buf.extend(chunk)
                    if buf is out:
                        arrivals.append((len(out), received))
            require(proc.wait(timeout=max(0, deadline - CLOCK()) / 1e9) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()
    diagnostics, marker, trailer = bytes(err).rpartition(b"\nBOLT_READ_TASK ")
    require(marker and b"BOLT_READ_TASK" not in diagnostics)
    start, stats = trailer.splitlines()
    return bytes(out), diagnostics, arrivals, int(start), decode(stats)


def answer_line(arm, out, answer):
    """Identify the exact answer boundary and report a provider metadata fallback."""
    lines = out.splitlines(keepends=True)
    require(lines and all(line.endswith(b"\n") for line in lines))
    if arm == "pi":
        require(len(lines) == 1 and out == (answer + "\n").encode())
        return len(out), False
    data = [decode(line) for line in lines]
    if arm == "claude":
        row, = data
        require(row["type"] == "result" and row["subtype"] == "success" and not row["is_error"]
                and row["num_turns"] == 2 and row["result"] == answer)
        return len(out), False
    if arm == "bolt":
        event, = [item for item in data if item["event"] == "terminal"]
        receipt = event["receipt"]
        ref, = receipt["references"]
        raw = source_for(answer).encode()
        digest = hashlib.sha256()
        for piece in (b"bolt.span/1", raw):
            digest.update(len(piece).to_bytes(8, "little"))
            digest.update(piece)
        require(event == data[-1] and type(event["exit"]) is int and type(receipt["exit"]) is int
                and event["exit"] == receipt["exit"] == 0 and event["status"] == receipt["status"] == "answered"
                and receipt["answer"] == answer and receipt["host_changes"] is False
                and receipt["provider"] == "local" and receipt["usage"]["local_requests"] == 2
                and receipt["usage"]["decisions"] == 2 and receipt["unresolved_effects"] == []
                and re.fullmatch("[a-f0-9]{64}", receipt["base"]) and ref["revision"] == receipt["base"]
                and ref["content"] == digest.hexdigest() and ref["path"] == LABEL.name
                and all(type(ref[k]) is int for k in ("from", "to", "line"))
                and (ref["from"], ref["to"], ref["line"]) == (0, len(raw), 1))
        return len(out), False
    require(arm == "codex" and data[-1]["type"] == "turn.completed"
            and sum(row["type"] == "turn.completed" for row in data) == 1)
    require(not any(item["type"] in ("error", "turn.failed") for item in data))
    completed = [(i, item["item"]) for i, item in enumerate(data) if item["type"] == "item.completed"]
    warnings = [row["message"] for _, row in completed if row["type"] == "error"]
    require(warnings in ([], [CODEX_METADATA_WARNING]))
    require(all(row["type"] in ("error", "command_execution", "agent_message") for _, row in completed))
    (read_index, read), = [(i, row) for i, row in completed if row["type"] == "command_execution"]
    require(type(read["exit_code"]) is int and read["exit_code"] == 0 and read["status"] == "completed"
            and read["aggregated_output"] == source_for(answer))
    (index, reply), = [(i, row) for i, row in completed if row["type"] == "agent_message"]
    require(read_index < index and reply["text"] == answer)
    return sum(len(line) for line in lines[:index + 1]), bool(warnings)


def run(arm, cycle, command):
    exchange = Exchange(arm, cycle)

    def unchanged():
        return list(PROJECT.iterdir()) == [LABEL] and LABEL.read_bytes() == exchange.source.encode()

    require(unchanged() and os.statvfs(PROJECT).f_flag & os.ST_RDONLY)
    options = arguments(exchange)
    out, err, arrivals, start, stats = collect(command + options)
    require(unchanged() and not exchange.failed and not exchange.auxiliary and len(exchange.requests) == 2)
    end, fallback = answer_line(arm, out, exchange.answer)
    received = next(t for limit, t in arrivals if end <= limit)
    # A custom local model name generates an informational warning on Claude.
    # Codex reports checking stdin for extra input when run non-interactively.
    allowed = {
        "claude": b'[claude-code:unrecognized_model] {"model":"offline-fixture","query_source":"sdk"}',
        "codex": b"Reading additional input from stdin...",
    }
    require(not err or err.strip() == allowed.get(arm))
    (first, reply, n), (evidence, final, m) = exchange.requests
    return dict(cycle=cycle, arm=arm, tool=TOOLS[arm], protocol=PROTOCOLS[arm],
                source_sha256=sha(exchange.source), result_sha256=exchange.result,
                answer_sha256=sha(exchange.answer), requests=2, request_bytes=[n, m],
                auxiliary=exchange.auxiliary, unchanged=True, exit=0, errors=0, metadata_fallback=fallback,
                first_ns=first-start, first_reply_ns=reply-start,
                evidence_ns=evidence-start, second_reply_ns=final-start,
                answer_ns=received-start, wall_ns=stats["wall_ns"],
                cpu_us=stats["cpu_us"], maxrss_kib=stats["maxrss_kib"],
                stdout_bytes=len(out), stderr_bytes=len(err))


if __name__ == "__main__":
    # The outer driver supplies only its read-only fixture and the exact
    # selected CLI in a new bwrap mount, network, PID and user namespace.
    if sys.argv[0] != "/measure" or not os.path.isfile("/timed"):
        raise SystemExit("Use bench_read_task.py.")
    os.umask(0o077)
    print(json.dumps(run(sys.argv[1], int(sys.argv[2]), sys.argv[3:])))

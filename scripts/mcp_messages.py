"""Guest-only Messages fixture for two coding clients using NymCode over stdio.

The launcher mounts just the selected command, synthetic checkout, Python
runtime and test drivers. Loopback stays inside its new network namespace.
No external endpoint, prompt input, tool selection or live auth is accepted.
"""
import http.server
import json
import os
from pathlib import Path
import runpy
import threading


PROMPT = "Where is the voucher applied?"
PREFIX = {"pi": "mcp__nymcode_demo__", "claude": "mcp__nymcode-demo__"}


def require(ok):
    if not ok:
        raise ValueError("Unexpected offline MCP exchange")


def text_block(content):
    if isinstance(content, str):
        return content
    part, = content
    require(part["type"] == "text")
    return part["text"]


def next_call(demo, observations):
    """Replay only the in-memory example decisions up to the next missing reply."""
    class Needed(Exception):
        pass

    previous = iter(observations)

    def answer(tool, **arguments):
        events = next(previous, None)
        if events is None:
            raise Needed(tool, arguments)
        return events

    try:
        demo["exercise"](answer)
    except Needed as request:
        return request.args
    require(next(previous, None) is None)
    return None


class Exchange:
    """Bind all three tool results to their exact calls before returning any answer."""

    def __init__(self, arm, demo, peer):
        self.arm, self.demo, self.peer = arm, demo, peer
        self.prefix = PREFIX[arm]
        self.calls = []
        self.observations = []
        self.auxiliary = 0
        self.failed = self.done = False

    def history(self, messages):
        goal, *tail = messages
        require(goal["role"] == "user" and text_block(goal["content"]) == PROMPT)
        # Claude can advertise deferred tools in one additional system message.
        if self.arm == "claude" and tail and tail[0]["role"] == "system":
            text_block(tail.pop(0)["content"])
        require(len(tail) == 2 * len(self.calls))
        observed = []
        for i, call in enumerate(self.calls):
            sent, received = tail[2*i:2*i+2]
            use, = sent["content"]
            result, = received["content"]
            require(sent["role"] == "assistant" and received["role"] == "user"
                    and use["type"] == "tool_use" and use["name"] == call["name"]
                    and use["input"] == call["input"] and result["type"] == "tool_result"
                    and use["id"] == call["id"] == result["tool_use_id"]
                    and result.get("is_error", False) is False)
            data = self.peer["decode"](text_block(result["content"]))
            require(set(data) == {"events"} and isinstance(data["events"], list))
            observed.append(data["events"])
        require(observed[:len(self.observations)] == self.observations)
        self.observations = observed

    def reply(self, body, size):
        require(not self.failed and not self.done and 0 < size <= self.peer["MAX_BODY"]
                and body["model"] == self.peer["MODEL"] and body["stream"] is True)
        names = [t["name"] for t in body["tools"]]
        if self.arm == "claude" and "DeferredToolPlaceholder" in names:
            names.remove("DeferredToolPlaceholder")
        require(sorted(names) == sorted(self.prefix + tool for tool in self.demo["TOOLS"]))
        self.history(body["messages"])
        action = next_call(self.demo, self.observations)
        index = len(self.calls)
        # Use the native read-task fixture's SSE framing with an explicit
        # tool name, fresh message and tool IDs, and the exact next arguments.
        parts = self.peer["messages"](self.arm, None if action else self.demo["ANSWER"])
        parts[0]["message"]["id"] = f"msg_mcp_{index}"
        if action:
            name, arguments = action
            require(index < 3)
            call = dict(id=f"toolu_mcp_{index}", name=self.prefix + name, input=arguments)
            self.calls.append(call)
            parts[1]["content_block"].update(id=call["id"], name=call["name"])
            parts[2]["delta"]["partial_json"] = json.dumps(arguments)
        else:
            require(index == 3)
            self.done = True
        return b"".join(b"event: " + p["type"].encode() + b"\ndata: " +
                        self.peer["encode"](p) + b"\n\n" for p in parts)


def invoke(arm, demo, run):
    """Run only inside the test namespace after adding the saved MCP registration."""
    require(__file__ == "/mcp-messages.py" and os.environ["HOME"] == "/home/bench")
    peer = runpy.run_path("/read-task-peer.py")
    exchange = Exchange(arm, demo, peer)
    model = peer["MODEL"]
    with http.server.HTTPServer(("127.0.0.1", 0), peer["Endpoint"]) as server:
        server.exchange = exchange
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            if arm == "pi":
                info = dict(id=model, name="Offline", contextWindow=131072, maxTokens=4096,
                            input=["text"], reasoning=False)
                provider = dict(api="anthropic-messages", baseUrl=url, apiKey="fixture", models=[info])
                path = Path("/home/bench/.pi/agent/models.json")
                with path.open("xb") as f:
                    f.write(peer["encode"](dict(providers=dict(fixture=provider))))
                result = run("--provider", "fixture", "--model", model, "--no-builtin-tools",
                             "--no-session", "-p", PROMPT)
                require(result == demo["ANSWER"] + "\n")
            else:
                # Claude's --bare skips its saved MCP registration. The profile
                # is disposable. Expose no built-in tools and permit three names.
                os.environ.update(ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="fixture")
                allow = ",".join(exchange.prefix + tool for tool in ("nymcode_start", "nymcode_inspect", "nymcode_finish"))
                result = peer["decode"](run("--model", model, "--tools", "", "--allowedTools", allow,
                                            "--no-session-persistence", "--max-turns", "4",
                                            "--output-format", "json", "-p", PROMPT))
                require(result["type"] == "result" and result["subtype"] == "success"
                        and result["is_error"] is False and result["num_turns"] == 4
                        and result["result"] == demo["ANSWER"])
        finally:
            server.shutdown()
            thread.join(timeout=1)
            if arm == "claude":
                del os.environ["ANTHROPIC_BASE_URL"], os.environ["ANTHROPIC_API_KEY"]
    require(exchange.done and not exchange.failed and exchange.auxiliary == 0)
    calls = [c["name"] for c in exchange.calls]
    report = dict(operation="offline Messages", requests=len(calls) + 1, tools=calls)
    return report, exchange.observations[-1][0]["receipt"]

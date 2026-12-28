"""One disposable decoder. Native launches never import the tasks, grader or scripted answers."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

SOURCE = Path(__file__).resolve().parents[3] / "integrations/local/peer.py"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
TRACE = Path("model.jsonl")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def packed(value):
    # Insertion order is part of the model interface. Do not sort grammar fields.
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def record(path, **item):
    with path.open("ab") as stream:
        stream.write(packed(item) + b"\n")


def plugin(peer, sources):
    """Explicitly trusted local Python, never selected from a model response or checkout."""
    for name, digest in sources:
        path = Path(name)
        require(path.is_absolute() and path.is_file() and not path.is_symlink() and sha(path.read_bytes()) == digest,
                "Presentation source changed")
    path = Path(sources[0][0])
    spec = importlib.util.spec_from_file_location("_private_presentation", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    require(module.install(peer) is None, "Expected install(peer) to modify the decoder in place")


def model_note(args):
    """Observe the actual message content, including any transformation, without retaining prose."""
    require(set(args) == {"messages", "temperature", "max_tokens", "response_format"}
            and args["temperature"] == 0 and args["max_tokens"] == 4096, "Unexpected generation controls")
    fmt = args["response_format"]
    require(set(fmt) == {"type", "schema"} and fmt["type"] == "json_object"
            and isinstance(fmt["schema"], dict), "Unexpected decoder grammar")
    messages = args["messages"]
    require(isinstance(messages, list) and 1 <= len(messages) <= 8
            and all(set(m) == {"role", "content"} and isinstance(m["content"], str)
                    and m["role"] in ("user", "system", "assistant") for m in messages), "Unexpected messages")
    size = sum(len(m["content"].encode()) for m in messages)
    require(0 < size <= 65536, "Unsupported decode size")
    return dict(messages=sha(packed(messages)), grammar=sha(packed(fmt["schema"])), model_bytes=size)


def action_kind(action):
    kind = action.get("op")
    if kind == "inspect":
        return "search" if action.get("query") else "read" if action.get("path") else "inspect-other"
    if kind == "change":
        return "finish-change" if "finish" in action else "change"
    if kind in ("finish", "discover"):
        return kind
    return "run-withheld" if kind == "run" else "unknown"


class Decisions:
    def __init__(self, peer, log):
        self.peer = peer
        self.path = log
        self.turn = 0
        self.decoding = False
        self.used = False
        self.guide = peer.guide_actions
        self.order = peer.operation_first

    def instrument(self):
        checked = self.peer.checked_runtime
        run = self

        def runtime(cls):
            class Observed(checked(cls)):
                def create_chat_completion(self, **args):
                    require(run.decoding and not run.used, "One decode per authorized decision")
                    run.used = True
                    record(TRACE, turn=run.turn, offered=model_note(args))
                    result = super().create_chat_completion(**args)
                    usage = result["usage"]
                    record(TRACE, turn=run.turn, usage=dict(input=usage["prompt_tokens"],
                                                            output=usage["completion_tokens"]))
                    return result

            return Observed
        self.peer.checked_runtime = runtime

    def inspect(self, request, checkpoint, sample):
        self.turn += 1
        require(self.turn <= 4 and set(request) == {"prompt", "response_schema", "model", "max_tokens"}
                and request["max_tokens"] == 4096, "Unexpected request shape")
        prompt = request["prompt"]
        view = self.peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        permissions = view["permissions"]
        writable = permissions["project_edits"]
        require(type(writable) is bool and set(permissions) == {"project_edits", "live", "host_commands"}
                and permissions["live"] is False and permissions["host_commands"] is False
                and view["mode"] == ("chat" if writable else "ask") and view["continued"] is False
                and "addons" not in view and view["checks"]["required"] is None,
                "Unexpected authority")
        schema = request["response_schema"]
        baseline = model_note(dict(messages=[dict(role="user", content=prompt)], temperature=0,
                                   response_format=dict(type="json_object", schema=self.guide(prompt, self.order(schema))),
                                   max_tokens=4096))
        info = dict(initial=sha(prompt.encode()) if self.turn == 1 else None, extra=0, bytes=len(prompt.encode()),
                    expected=baseline, schema=sha(packed(schema)), goal=sha(view["goal"].encode()), write=writable)
        if self.turn == 1:
            obs, = view["recent"]
            item = obs["result"]
            require(obs["op"] == "inspect" and item["base"] == obs["base"] == view["base"] == "r0"
                    and item["span"] == "s1" and item["editable"] is writable
                    and item["start"] == item["end"] and view["omissions"] == 0
                    and "s1" in view["response"] and ('"change"' in view["response"]) == writable,
                    "Expected one guided observation")
            info["read"] = dict(line=item["start"], path=sha(item["path"].encode()), text=sha(item["text"].encode()))
        record(self.path, **info)
        self.used = False
        self.decoding = True
        try:
            reply = sample(request, checkpoint)
        finally:
            self.decoding = False
        kind = action_kind(reply["action"])
        record(self.path, op=kind)
        require(kind not in ("run-withheld", "unknown"), "Local commands and unsupported tools withheld")
        return reply


def main():
    require(sys.flags.isolated and sha(SOURCE.read_bytes()) == PEER, "Wrong release peer")
    sys.path.insert(0, str(SOURCE.parent))
    import peer
    require(Path(peer.__file__).resolve() == SOURCE, "Different peer loaded")
    script, log, *args = sys.argv
    require(re.fullmatch(r"c\d\d-(ask|fix)\.log", log), "Expected a local observation path")
    engine = Decisions(peer, Path(log))
    sys.argv = [script, *args]
    fixture = "--fixture" in args
    if fixture:
        require(not Path("adapter.json").exists(), "Cannot load an adapter in scripted checks")
        actions = iter(json.loads(Path("controls.json").read_bytes()))

        def step(_request, _checkpoint):
            return dict(action=next(actions), input_tokens=0, output_tokens=0)

        peer.decide_fixture = lambda request, check: engine.inspect(request, check, step)
    else:
        require("--gguf" in args and "--operation-first" in args and not Path("controls.json").exists(),
                "Unexpected native setup")
        engine.instrument()
        if Path("adapter.json").exists():
            plugin(peer, json.loads(Path("adapter.json").read_bytes()))
        original = peer.llama_backend

        def native(*args, **kwargs):
            import llama_cpp
            require(llama_cpp.__version__ == "0.3.19" and not llama_cpp.llama_supports_gpu_offload()
                    and not kwargs["reuse_prefix"] and not kwargs["action_layout"] and not kwargs["interrupt_eval"]
                    and kwargs["op_first"] and kwargs["guide"], "Unexpected model settings")
            identity, decide = original(*args, **kwargs)
            return identity, lambda request, check: engine.inspect(request, check, decide)

        peer.llama_backend = native
        sys.argv.append("--guide-actions")
    peer.main()


if __name__ == "__main__":
    main()

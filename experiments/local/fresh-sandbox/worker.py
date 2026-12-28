"""Runs in the offline peer namespace. No native access to the suite or the grader."""
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import sys


MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
STEPS = 4
MIB = 4096
ANCHOR = "/work/project"


class InvalidMethod(Exception):
    """Stop the peer instead of letting an experimental protocol error look like a model failure."""


def require(ok, message):
    if not ok:
        raise InvalidMethod(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def compact(obj):
    # Preserve property order. Two grammars with different field order are different presentations.
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def presentation(messages, schema):
    require(type(messages) is list and len(messages) == 1 and set(messages[0]) == {"role", "content"}
            and messages[0]["role"] == "user" and isinstance(messages[0]["content"], str)
            and isinstance(schema, dict), "Unexpected decoder arguments")
    size = len(messages[0]["content"].encode())
    require(0 < size <= 65536, "Prompt outside the local budget")
    return dict(messages=sha(compact(messages)), grammar=sha(compact(schema)), bytes=size)


def classify(contract, state, action):
    """Filter capabilities only. Never look up the answer, rewrite a proposal or run code."""
    op = action.get("op")
    if op == "inspect":
        if (set(action) == {"op", "path", "start", "end", "query"}
                and action["path"] in (contract["path"], contract["target"])
                and all(type(action[k]) is int and 0 <= action[k] < 2**32 for k in ("start", "end"))
                and isinstance(action["query"], str)):
            return "search" if action["query"] else "inspect"
        return "denied-scope"
    if op == "discover" and set(action) == {"op", "name"} and action["name"] in ("workspace", "tools"):
        return "discover"
    if (op == "finish" and set(action) == {"op", "answer", "refs"} and isinstance(action["answer"], str)
            and type(action["refs"]) is list and all(isinstance(ref, str) for ref in action["refs"])):
        return "finish"
    if op == "change":
        if (contract["mode"] == "chat" and set(action) == {"op", "base", "edits"}
                and state["base"] == action["base"] == "r0" and state["remaining_edits"] == 1
                and type(action["edits"]) is list and len(action["edits"]) == 1):
            edit = action["edits"][0]
            if (isinstance(edit, dict) and set(edit) == {"old", "new", "span"}
                    and all(type(edit[k]) is str for k in edit) and edit["old"]
                    and re.fullmatch(r"s[1-9][0-9]*", edit["span"])):
                for item in state["recent"]:
                    view = item.get("result")
                    if (item.get("op") == "inspect" and isinstance(view, dict)
                            and view.get("path") == contract["target"] and view.get("editable") is True
                            and view.get("base") == state["base"] and view.get("span") == edit["span"]):
                        return "change"
        return "denied-edit"
    return "denied-operation"


def runtime():
    sys.path.insert(0, "/packages")
    import llama_cpp
    require(llama_cpp.__version__ == "0.3.19" and not llama_cpp.llama_supports_gpu_offload(), "CPU only")
    return llama_cpp


def install(peer, path, pin):
    # The producer reviews this executable input. A hash pins that review.
    from importlib.util import module_from_spec, spec_from_file_location
    require(sha(path.read_bytes()) == pin, "Different presentation")
    spec = spec_from_file_location("_presentation", path)
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.install(peer)


class Observer:
    def __init__(self, log, contract, peer):
        self.log = log
        self.contract = contract
        self.strict = peer.strict_object
        self.ordinary = peer.operation_first
        self.turn = 0
        self.active = False

    def watch(self, binding):
        # Install below any optional presentation hook. Observe the actual
        # sampling request and bind the peer action to the raw decoder reply.
        original = binding.Llama.create_chat_completion

        def observe(model, *args, **kwargs):
            require(self.active and not self.offered and not args
                    and set(kwargs) == {"messages", "response_format", "max_tokens", "temperature"}
                    and kwargs["max_tokens"] == 4096 and kwargs["temperature"] == 0,
                    "Extra call or changed sampling")
            fmt = kwargs["response_format"]
            require(set(fmt) == {"type", "schema"} and fmt["type"] == "json_object", "Different format")
            offered = presentation(kwargs["messages"], fmt["schema"])
            choices = fmt["schema"]["properties"]["action"]["anyOf"]
            require(offered["messages"] == self.expected["messages"]
                    and any(item["properties"]["op"]["enum"] in (["finish"], ["discover"])
                            for item in choices), "Changed user text or forced proposal")
            self.offered = True
            self.log(offered=offered)
            result = original(model, **kwargs)
            counts = result["usage"]
            self.log(usage=dict(input=counts["prompt_tokens"], output=counts["completion_tokens"]))
            choice, = result["choices"]
            if choice["finish_reason"] == "stop":
                body = self.strict(choice["message"]["content"])
                if set(body) == {"action"} and isinstance(body["action"], dict):
                    self.raw = compact(dict(input_tokens=counts["prompt_tokens"],
                                            output_tokens=counts["completion_tokens"], action=body["action"]))
            return result

        binding.Llama.create_chat_completion = observe

    def decide(self, request, checkpoint):
        self.turn += 1
        require(self.turn <= STEPS and set(request) == {"prompt", "response_schema", "model", "max_tokens"}
                and request["max_tokens"] == 4096, "Unexpected controller request")
        prompt = request["prompt"]
        state = self.strict(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        edit = self.contract["mode"] == "chat"
        require(sha(state["goal"].encode()) == self.contract["goal"] and state["mode"] == self.contract["mode"]
                and state["continued"] is False and state["project"] == ANCHOR
                and state["permissions"] == dict(live=True, sandboxed=True, host_commands=False,
                                                  private_edits=edit, project_edits=False)
                and "addons" not in state and "conversation" not in state
                and (self.turn > 1 or (state["base"] == "r0" and state["recent"] == [] and state["files"] == [])),
                "Different goal, history or permissions")
        expected = presentation([dict(role="user", content=prompt)], self.ordinary(request["response_schema"]))
        self.expected = expected
        self.log(expected=expected)
        script = self.contract.get("script")
        if script is not None:
            action = script[self.turn - 1]
            if action is None:
                raise EOFError
            decision = dict(input_tokens=0, output_tokens=0, action=action)
        else:
            self.active, self.offered, self.raw = True, False, None
            try:
                decision = self.decode(request, checkpoint)
            finally:
                self.active = False
            require(self.offered and self.raw == compact(decision), "Response was changed after decoding")
        kind = classify(self.contract, state, decision["action"])
        self.log(result=dict(op=kind, peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
        if kind.startswith("denied-"):
            raise EOFError
        return decision


def main():
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "Isolated Python required")
    cap = MIB * 1048576
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    if sys.argv[1:] == ["runtime"]:
        runtime()
        print("CPU runtime ready")
        return
    key = bytes.fromhex(os.environ.pop("BOLT_LOCAL_SECRET"))
    sys.path.insert(0, "/worker")
    require(sha(Path("peer.py").read_bytes()) == PEER, "Mismatched peer")
    import peer
    contract = peer.strict_object(Path("contract.json").read_bytes())
    with open("/exchange/steps", "xb", buffering=0) as stream:
        def record(**entry):
            data = compact(entry) + b"\n"
            require(stream.write(data) == len(data), "Lost peer event")

        monitor = Observer(record, contract, peer)
        serve = peer.serve
        identity = peer.FIXTURE
        if "script" not in contract:
            monitor.watch(runtime())
            if contract["adapter"]:
                install(peer, Path("/worker/presentation.py"), contract["adapter"])
            identity, monitor.decode = peer.llama_backend(Path("/model.gguf"), 2, 512, op_first=True)
            require(identity == MODEL and not isinstance(monitor.decode, peer.PrefixSession), "Wrong decoder")
        serve(Path("/exchange/peer"), MIB, identity, monitor.decide, key)


if __name__ == "__main__":
    main()

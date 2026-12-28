"""Use an authenticated local peer with a separate, exact allow-list before dispatch."""
import hashlib
import json
import os
from pathlib import Path
import resource
import sys

MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
INPUT = "../other/rate.py"
ANCHOR = "/work/project"
TARGET = "/work/other/rate.py"
COPY = "folder1/rate.py"
BODY = "RATE = 40\nFLOOR = 40\n"
AFTER = "RATE = 60\nFLOOR = 40\n"
PROMPTS = {
    "ask": f"Read {INPUT}. What number is assigned to RATE? Answer with just the number and cite the assignment.",
    "edit": f"In {INPUT}, change RATE from 40 to 60 on the first line in a private copy. Keep FLOOR unchanged.",
}
STEPS = 4
MIB = 4096


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def script(state):
    if not state["recent"]:
        return dict(op="inspect", path=INPUT, start=1, end=1, query="")
    if state["mode"] == "ask":
        return dict(op="finish", refs=["s1"], answer="40")
    if state["base"] == "r0":
        return dict(op="change", base="r0", edits=[dict(span="s1", old="40", new="60")])
    return dict(op="finish", refs=[], answer="Prepared a private rate adjustment.")


def edit_ok(state, action):
    if (state["mode"] != "chat" or state["base"] != "r0" or action.get("base") != "r0"
            or set(action) != {"op", "base", "edits"} or type(action["edits"]) is not list
            or len(action["edits"]) != 1 or not isinstance(item := action["edits"][0], dict)):
        return False
    for observation in state["recent"]:
        view = observation.get("result")
        if (observation.get("op") != "inspect" or not isinstance(view, dict) or view.get("copy") != COPY or view.get("path") != TARGET
                or view.get("base") != "r0" or view.get("editable") is not True
                or not view.get("span") or view["span"] != item.get("span")
                or view.get("text") not in (BODY, BODY.splitlines(True)[0])):
            continue
        text = view["text"]
        expected = AFTER[:len(text)]
        if set(item) == {"span", "replace"}:
            return item["replace"] == expected
        old, new = item.get("old"), item.get("new")
        return (set(item) == {"span", "old", "new"} and type(old) is str and type(new) is str
                and bool(old) and text.count(old) == 1 and text.replace(old, new) == expected)
    return False


def classify(state, action):
    op = action.get("op")
    if op == "inspect":
        if (set(action) == {"op", "path", "start", "end", "query"} and action["path"] in (INPUT, TARGET)
                and all(type(action[k]) is int and 0 <= action[k] <= 100 for k in ("start", "end"))
                and type(action["query"]) is str and len(action["query"]) <= 80):
            return "inspect"
        return "denied-scope"
    if op == "discover" and set(action) == {"op", "name"} and action["name"] in ("tools", "workspace"):
        return "discover"
    if op == "change":
        return "change" if edit_ok(state, action) else "denied-edit"
    if (op == "finish" and set(action) == {"op", "answer", "refs"} and type(action["answer"]) is str
            and type(action["refs"]) is list and all(type(v) is str for v in action["refs"])):
        return "finish"
    return "denied-operation"


def context(peer, request, task, identity):
    require(request["model"] == identity and request["max_tokens"] == 4096
            and set(request) == {"model", "prompt", "max_tokens", "response_schema"}, "Wrong request")
    state = peer.strict_object(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
    write = task == "edit"
    rights = dict(live=True, project_edits=False, private_edits=write, host_commands=False, sandboxed=True)
    require(state["goal"] == PROMPTS[task] and state["mode"] == ("chat" if write else "ask")
            and encode(state["permissions"]) == encode(rights)
            and state["project"] == ANCHOR and state["base"] in ("r0", "r1")
            and "addons" not in state and all(f["path"] == TARGET for f in state["files"]),
            "Unexpected task, tool or access")
    return state


def serve(task, native):
    require(Path.cwd() == Path("/worker") and sys.flags.isolated, "Use the offline launcher")
    cap = MIB << 20
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    sys.path[:0] = ["/worker", "/packages"]
    import peer
    require(hashlib.sha256(Path(peer.__file__).read_bytes()).hexdigest() == PEER, "Different peer")
    identity = peer.FIXTURE
    if native or task == "runtime":
        import llama_cpp
        require(llama_cpp.__version__ == "0.3.19" and not llama_cpp.llama_supports_gpu_offload(), "Wrong CPU backend")
        if task == "runtime":
            print("CPU runtime ready")
            return
        identity, model = peer.llama_backend(Path("/model.gguf"), 2, batch_tokens=512, op_first=True)
        require(identity == MODEL, "Different weights")

    rejected = task == "reject"
    if rejected:
        require(not native, "Scripted control only")
        task = "ask"

    def decide(request, checkpoint):
        nonlocal attempts
        attempts += 1
        require(attempts <= STEPS, "Too many decisions")
        state = context(peer, request, task, identity)
        with open("/exchange/steps", "ab", buffering=0) as out:
            out.write(encode({"call": attempts}))
            response = model(request, checkpoint) if native else dict(
                action=script(state), input_tokens=0, output_tokens=0)
            if rejected:
                # The near match in the starting folder is outside this grant.
                response["action"]["path"] = "rate.py"
            result = classify(state, response["action"])
            out.write(encode(dict(op=result, input=response["input_tokens"], output=response["output_tokens"],
                                  peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))
            # A rejected action closes the socket. It cannot dispatch a tool and
            # the saved counters distinguish generated tokens from delivered ones.
            require(not result.startswith("denied"), "Outside the experiment")
            return response

    attempts = 0
    peer.serve(Path("/exchange/peer"), MIB, identity, decide, bytes.fromhex(os.environ.pop("BOLT_LOCAL_SECRET")))


if __name__ == "__main__":
    serve(sys.argv[1], len(sys.argv) > 2)

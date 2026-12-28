"""Synthetic trial worker. No project, host account, network, scoring code or hidden tests."""
from pathlib import Path
import os
import resource
import sys
from time import monotonic_ns

sys.path.insert(0, "/worker")
import worker as base

require, sha, encode = base.require, base.sha, base.compact


def receive(stream, profile, peer, chat, adapter, decode):
    turn = 0

    def write(**item):
        line = encode(item) + b"\n"
        require(len(line) <= 2048 and stream.write(line) == len(line), "Missing worker observation")

    def decide(request, checkpoint):
        nonlocal turn
        turn += 1
        require(turn <= base.STEPS and set(request) == {"model", "prompt", "response_schema", "max_tokens"}
                and request["max_tokens"] == 4096, "Unexpected request")
        state = peer.strict_object(request["prompt"][:-1].rsplit("\n", 1)[1])
        write_access = profile["mode"] == "chat"
        require(state["mode"] == profile["mode"] and state["project"] == base.ANCHOR
                and profile["goal"] == sha(state["goal"].encode()) and state["continued"] is False
                and state["permissions"] == dict(live=True, sandboxed=True, private_edits=write_access,
                                                  project_edits=False, host_commands=False)
                and "addons" not in state and "conversation" not in state, "Unexpected project or history")
        if turn == 1:
            selected = profile["arm"] != "plain"
            require(state["base"] == "r0" and len(state["files"]) == len(state["recent"]) == int(selected)
                    and (not selected or state["recent"][0]["result"]["path"] == profile["target"]),
                    "Unexpected opening evidence")
        write(expected=sha(encode([request["prompt"], request["response_schema"]])))
        # For the synthetic control, only test the static eligibility rules
        # against the intended model identity. No fixture can invoke a model.
        offer = None
        if profile["arm"] == "lines":
            offer = adapter.present(peer, dict(request, model=base.MODEL) if decode is None else request)
        actual = offer.render(request) if offer else chat.permitted(peer, request)
        schema = actual["response_schema"]
        write(offered=dict(prompt=sha(actual["prompt"].encode()), schema=sha(encode(schema)),
                           size=len(actual["prompt"].encode()), lines=bool(offer)))
        if decode is None:
            choice = profile["script"][turn-1]
            if offer:
                require("choice" in choice, "Unknown scripted offer")
                proposal = choice["choice"]
            else:
                require("action" in choice, "Changed ordinary presentation")
                proposal = choice["action"]
            result = dict(input_tokens=0, output_tokens=0, action=proposal)
            elapsed = 0
        else:
            start = monotonic_ns()
            result = decode(actual, checkpoint)
            elapsed = monotonic_ns() - start
        raw = result["action"]
        write(usage=dict(input=result["input_tokens"], output=result["output_tokens"],
                         decoded=sha(encode(raw)), ns=elapsed))

        def record(kind, dispatched):
            write(result=dict(op=kind, proposal=sha(encode(dispatched)) if dispatched else None,
                              rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
        if offer:
            try:
                result = dict(result, action=offer.translate(raw))
            except ValueError:
                record("invalid", None)
                raise EOFError from None
        kind = base.classify(profile, state, result["action"])
        if kind == "change" and not profile["allow_change"]:
            kind = "denied-edit"
        record(kind, result["action"])
        # A narrow measurement rig can decline a tool, never add a right.
        if kind.startswith("denied-"):
            raise EOFError
        return result

    return decide


def main():
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "Need isolated Python")
    cap = base.MIB * 1048576
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    key = bytes.fromhex(os.environ.pop("BOLT_LOCAL_SECRET"))
    import peer
    import chat
    import adapter
    profile = peer.strict_object(Path("contract.json").read_bytes())
    require(sha(Path("peer.py").read_bytes()) == base.PEER and profile["arm"] in ("plain", "marked", "lines")
            and sha(Path("adapter.py").read_bytes()) == profile["adapter"]
            and sha(Path("chat.py").read_bytes()) == profile["launcher"], "Unrecognized bridge or decoder")
    decode, model = None, peer.FIXTURE
    if "script" not in profile:
        base.runtime()
        model, decode = peer.llama_backend(Path("/model.gguf"), 2, 512, interrupt_eval=True)
        require(model == base.MODEL and not isinstance(decode, peer.PrefixSession), "Wrong runtime")
    with open("/exchange/steps", "xb", buffering=0) as stream:
        peer.serve(Path("/exchange/peer"), base.MIB, model,
                   receive(stream, profile, peer, chat, adapter, decode), key)


if __name__ == "__main__":
    main()

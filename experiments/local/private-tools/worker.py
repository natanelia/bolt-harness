"""Check the exact compact request and grammar just before CPU evaluation."""
from hashlib import sha256
from pathlib import Path
import sys

if __name__ != "__main__" or Path.cwd() != Path("/worker") or not sys.flags.isolated:
    raise SystemExit("Use the isolated driver")
sys.path.insert(0, "/worker")
import decisions
import adapter
import validator
import peer

original = peer.checked_runtime
serve = peer.serve
expected = active = None


def script(state):
    if not state["recent"]:
        selection = {"read": decisions.INPUT}
    elif state["mode"] == "ask":
        selection = {"answer": "40"}
    elif state["base"] == "r0":
        selection = {"replace": decisions.BODY.splitlines()[0], "with": decisions.AFTER.splitlines()[0]}
    else:
        selection = {"answer": "Prepared a private rate adjustment."}
    return active.translate(selection)


def digest(schema):
    return sha256(adapter.compact(schema).encode()).hexdigest()


def guard(binding):
    class Measured(original(binding)):
        def create_chat_completion(self, **kwargs):
            msg, = kwargs["messages"]
            actual = msg["content"], digest(kwargs["response_format"]["schema"])
            adapter.require(actual == expected)
            return super().create_chat_completion(**kwargs)
    return Measured


def observed(directory, memory, model, decide, key):
    def selection(request, checkpoint):
        global active, expected
        original = prompt = request["prompt"]
        schema = peer.operation_first(request["response_schema"])
        active = adapter.present(peer, validator, prompt, schema)
        if active:
            prompt, schema = active.prompt, active.grammar()
        expected = prompt, digest(schema)
        try:
            with open("/exchange/projection", "ab", buffering=0) as out:
                out.write(decisions.encode(dict(content=sha256(prompt.encode()).hexdigest(), grammar=expected[1],
                    before=len(original.encode()), after=len(prompt.encode()), compact=active is not None)))
            return decide(request, checkpoint)
        finally:
            expected = active = None
    return serve(directory, memory, model, selection, key)


peer.checked_runtime = guard
peer.serve = observed
decisions.script = script
adapter.install(peer, validator)
decisions.serve(sys.argv[1], sys.argv[2:] == ["native"])

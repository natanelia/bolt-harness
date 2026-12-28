"""Install the decoder selector inside the same disposable cross-folder worker."""
import json
from pathlib import Path
import sys

if __name__ != "__main__" or Path.cwd() != Path("/worker") or not sys.flags.isolated:
    raise SystemExit("Use the isolated driver")
sys.path.insert(0, "/worker")
import decisions
import adapter as mask
import peer

# The shortest initial offer uses one complete read and an optional
# whole-line edit. Check that the scripted calls fit these same shapes.
official = decisions.script


def script(state):
    choice = official(state)
    if choice["op"] == "inspect":
        choice["end"] = 0
    if choice["op"] == "change":
        choice["edits"][0].update(old=decisions.BODY.splitlines()[0],
                                  new=decisions.AFTER.splitlines()[0])
    return choice


decisions.script = script
original = peer.checked_runtime
serve = peer.serve
target = None


def grammar_id(schema):
    return mask.fingerprint(json.dumps(schema, ensure_ascii=False, separators=(",", ":")))


def guard(binding):
    class Measured(original(binding)):
        def create_chat_completion(self, **kwargs):
            msg, = kwargs["messages"]
            actual = msg["content"], grammar_id(kwargs["response_format"]["schema"])
            mask.require(actual == target)
            return super().create_chat_completion(**kwargs)
    return Measured


def observed(directory, memory, model, decide, key):
    def selection(request, checkpoint):
        global target
        prompt = request["prompt"]
        grammar = peer.operation_first(request["response_schema"])
        filtered = mask.narrow(peer, prompt, grammar)
        digest = grammar_id(filtered)
        target = prompt, digest
        try:
            with open("/exchange/projection", "ab", buffering=0) as out:
                out.write(decisions.encode(dict(prompt=mask.fingerprint(prompt), grammar=digest,
                                                masked=filtered is not grammar)))
            return decide(request, checkpoint)
        finally:
            target = None
    return serve(directory, memory, model, selection, key)


peer.checked_runtime = guard
peer.serve = observed
mask.install(peer)
decisions.serve(sys.argv[1], sys.argv[2:] == ["native"])

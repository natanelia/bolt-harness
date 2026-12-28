"""Use the original independent observer and scope filter with a shorter, pinned presentation."""
from pathlib import Path
import sys

if __name__ != "__main__" or Path.cwd() != Path("/worker") or not sys.flags.isolated:
    raise SystemExit("Use the offline transfer driver")
sys.path.insert(0, "/worker")
import worker as original
from worker import require, compact, presentation, sha
import validator
import adapter
import peer


def install(actual, path, pin):
    require(actual is peer and sha(path.read_bytes()) == pin == sha(Path(adapter.__file__).read_bytes()),
            "Different presentation")
    adapter.install(peer, validator)


def scripted(action, state, offer):
    """Translate the original positive control into a model selection, before any native runs."""
    op = action["op"]
    if op == "inspect":
        return {"read": action["path"]}
    if op == "finish":
        return {"answer": action["answer"]}
    require(op == "change", "Unknown control")
    item, = action["edits"]
    before = state["recent"][0]["result"]["text"]
    require(before.count(item["old"]) == 1, "Ambiguous control")
    after = before.replace(item["old"], item["new"])
    old, new = next((a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True) if a != b)
    require(old in offer.lines and before.replace(old, new) == after, "Different private edit")
    return {"replace": old, "with": new}


class Compact(original.Observer):
    def __init__(self, log, contract, actual):
        super().__init__(self.observe, contract, actual)
        self.raw_log = log
        require("script" in contract or set(contract) == {"adapter", "mode", "goal", "path", "target"},
                "Unexpected native inputs")

    def observe(self, **item):
        if "expected" in item:
            require(item["expected"] == self.controller, "Changed controller input")
            self.raw_log(expected=self.planned)
            self.raw_log(controller=self.controller)
        else:
            self.raw_log(**item)

    def decide(self, request, checkpoint):
        prompt, schema = request["prompt"], self.ordinary(request["response_schema"])
        self.controller = presentation([dict(role="user", content=prompt)], schema)
        self.offer = adapter.present(peer, validator, prompt, schema)
        self.planned = self.controller if not self.offer else presentation(
            [dict(role="user", content=self.offer.prompt)], self.offer.grammar())
        if "script" in self.contract:
            require(self.offer, "Missing scripted offer")
            state = self.strict(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
            controls = self.contract["script"]
            decision = scripted(controls[self.turn], state, self.offer)
            controls[self.turn] = self.offer.translate(decision)
        return super().decide(request, checkpoint)

    def watch(self, binding):
        generate = binding.Llama.create_chat_completion

        def sample(model, *args, **kwargs):
            require(self.active and not self.offered and not args
                    and set(kwargs) == {"messages", "response_format", "max_tokens", "temperature"}
                    and kwargs["max_tokens"] == 4096 and kwargs["temperature"] == 0,
                    "Extra decoder call or changed limits")
            fmt = kwargs["response_format"]
            require(set(fmt) == {"type", "schema"} and fmt["type"] == "json_object", "Wrong grammar type")
            sent = presentation(kwargs["messages"], fmt["schema"])
            require(sent == self.planned, "Unexpected text or grammar at decoder")
            self.offered = True
            self.log(offered=sent)
            result = generate(model, **kwargs)
            counts = result["usage"]
            self.log(usage=dict(input=counts["prompt_tokens"], output=counts["completion_tokens"]))
            choice, = result["choices"]
            if choice["finish_reason"] == "stop":
                body = self.strict(choice["message"]["content"])
                action = self.offer.translate(body) if self.offer else body["action"]
                self.raw = compact(dict(input_tokens=counts["prompt_tokens"],
                                        output_tokens=counts["completion_tokens"], action=action))
            return result

        binding.Llama.create_chat_completion = sample


original.Observer = Compact
original.install = install
original.main()

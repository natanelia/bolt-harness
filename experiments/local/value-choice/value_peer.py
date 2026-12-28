#!/usr/bin/env python3
"""Opt-in user-started peer with one local, explicitly decoded value choice."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import value_choice as adapter

SOURCE = HERE.parents[2] / "integrations/local/peer.py"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"


def load_peer():
    if sha256(SOURCE.read_bytes()).hexdigest() != PEER:
        raise SystemExit("Review this experiment for the new local peer first.")
    spec = spec_from_file_location("_experimental_bolt_peer", SOURCE)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def present(peer, prompt, schema, enabled, trace):
    offer = adapter.prepare(peer, prompt, schema) if enabled else None
    if offer is not None:
        prompt, schema = offer.prompt, offer.schema
    if trace:
        # Only the isolated synthetic study enables this sink. No user-project logs.
        data = prompt.encode()
        trace(dict(offered=("pair" if offer.write else "cite") if offer else None,
                   model_bytes=len(data), prompt_sha256=sha256(data).hexdigest(),
                   grammar_sha256=sha256(adapter.compact(schema).encode()).hexdigest()))
    return offer


def complete(peer, sample, args, *, enabled, trace=None):
    """Adapt only the final, guided CPU decoder call. Retain the original token counts."""
    try:
        message, = args["messages"]
        fmt = args["response_format"]
        adapter.require(set(args) == {"messages", "response_format", "max_tokens", "temperature"}
                        and set(message) == {"role", "content"} and message["role"] == "user"
                        and set(fmt) == {"type", "schema"} and fmt["type"] == "json_object"
                        and args["max_tokens"] == 4096 and args["temperature"] == 0)
        prompt, schema = message["content"], fmt["schema"]
    except (KeyError, TypeError, ValueError):
        return sample(**args)
    offer = present(peer, prompt, schema, enabled, trace)
    if offer is not None:
        args = dict(args, messages=[dict(message, content=offer.prompt)],
                    response_format=dict(fmt, schema=offer.schema))
    raw = sample(**args)
    if offer is None:
        return raw
    choice, = raw["choices"]
    if choice["finish_reason"] != "stop":
        return raw  # The peer rejects interrupted decodes. Never expand a partial answer.
    message = choice["message"]
    content = message["content"]
    adapter.require(isinstance(content, str) and len(content.encode()) <= 65536)
    body = peer.strict_object(content)
    adapter.require(set(body) == {"action"} and isinstance(body["action"], dict))
    action = offer.expand(body["action"])
    if action is body["action"]:
        return raw
    if trace:
        trace(dict(expanded=body["action"]["op"]))
    translated = dict(message, content=adapter.compact(dict(action=action)))
    return dict(raw, choices=[dict(choice, message=translated)])


def install(peer, *, enabled=True, trace=None):
    """Install only in a private module instance, upstream of all ordinary Rust checks."""
    adapter.require(Path(peer.__file__).resolve() == SOURCE and sha256(SOURCE.read_bytes()).hexdigest() == PEER)
    previous = peer.checked_runtime

    def runtime(runtime_type):
        class Decoder(previous(runtime_type)):
            def create_chat_completion(self, **kwargs):
                return complete(peer, super().create_chat_completion, kwargs, enabled=enabled, trace=trace)

        return Decoder

    peer.checked_runtime = runtime


def main():
    allowed = {"--gguf", "--threads", "--memory-mib", "--batch-tokens", "--interrupt-eval", "--help"}
    if any(arg.startswith("--") and arg.split("=", 1)[0] not in allowed for arg in sys.argv[1:]):
        raise SystemExit("This experiment requires an uncached CPU GGUF peer with guided actions.")
    peer = load_peer()
    install(peer)
    sys.argv.extend(["--operation-first", "--guide-actions"])
    peer.main()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        raise SystemExit("Private local experiment stopped.") from None

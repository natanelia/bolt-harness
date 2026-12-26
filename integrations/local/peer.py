#!/usr/bin/env python3
"""A user-started Bolt model peer. Reads one preinstalled GGUF or uses a fixture."""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import resource
import secrets
import select
import socket
import struct
import sys

HELLO = b"bolt.local/1 hello\0"
REQUEST = b"bolt.local/1 request\0"
RESPONSE = b"bolt.local/1 response\0"
FIXTURE = hashlib.sha256(b"bolt.local/1 deterministic fixture").hexdigest()


def exact(conn, n):
    chunks = bytearray()
    while len(chunks) < n:
        part = conn.recv(n - len(chunks))
        if not part:
            raise EOFError
        chunks.extend(part)
    return bytes(chunks)


def prompt_state(prompt):
    # The Rust projection ends its single JSON line with LF. Unicode line and
    # paragraph separators are ordinary JSON string content, not delimiters.
    start = prompt.removesuffix("\n").rfind("\n") + 1
    return start, strict_object(prompt[start:])


def decide_fixture(request, _checkpoint=None):
    # The fixture only proposes the documented two-turn spelling exercise.
    _, ctx = prompt_state(request["prompt"])
    if not ctx["recent"]:
        action = {"op": "inspect", "path": ctx["files"][0]["path"], "start": 1, "end": 0, "query": ""}
    else:
        span = ctx["recent"][-1]["result"]["span"]
        if ctx["mode"] == "ask":
            action = {"op": "finish", "refs": [span], "answer": "The label is defined in the cited file."}
        else:
            action = {"op": "change", "base": ctx["base"], "edits": [{"span": span, "old": "Grey", "new": "Gray"}]}
    # Synthetic counts are deliberately zero. No tokenizer or inference ran.
    return {"input_tokens": 0, "output_tokens": 0, "action": action}


def strict_object(frame):
    # Re-encoding a plain dict would erase duplicate fields before the
    # controller could see and reject them. Check every object first.
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("Repeated JSON field")
        return value

    def reject(_):
        raise ValueError("Non-finite JSON number")

    value = json.loads(frame, object_pairs_hook=unique, parse_constant=reject)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def connection_check(conn):
    # Each connection carries exactly one request and one response. After
    # receiving the authenticated request, any more input (including EOF)
    # invalidates it. No background reader has to own the connection.
    events = select.poll()
    events.register(conn, select.POLLIN)

    def checkpoint():
        if events.poll(0):
            raise EOFError

    return checkpoint


def checked_runtime(runtime):
    # Chat formatters can override caller-supplied stopping criteria.
    # Check the connection at the public evaluation boundary instead.
    class LocalModel(runtime):
        checkpoint = None

        def eval(self, tokens):
            if self.checkpoint is None:
                return super().eval(tokens)
            # Preserve the native batch boundaries. These checks work even
            # when the optional in-evaluation CPU callback is unavailable.
            for start in range(0, len(tokens), self.n_batch):
                self.checkpoint()
                super().eval(tokens[start:start + self.n_batch])
            self.checkpoint()

    return LocalModel


class NativeCancel:
    """One CPU model, one in-flight request, one synchronous abort callback."""

    def __init__(self, model, binding):
        self.binding = binding
        self.check = None
        self.cancelled = False
        # llama.cpp borrows this function pointer. Keep its Python owner
        # alive until the model closes, including while no client is active.
        model.bolt_abort_hook = binding.ggml_abort_callback(self.poll)
        binding.llama_set_abort_callback(model.ctx, model.bolt_abort_hook, None)

    def poll(self, _data):
        # A Python exception must never propagate through the C callback.
        if self.cancelled:
            return True
        try:
            if self.check is not None:
                self.check()
        except BaseException:
            self.cancelled = True
        return self.cancelled

    def release(self, model):
        self.check = None
        if self.cancelled:
            # llama_decode can leave an already processed microbatch in
            # memory. Stop serving if the reset cannot be confirmed.
            try:
                self.binding.llama_synchronize(model.ctx)
                memory = self.binding.llama_get_memory(model.ctx)
                if not memory:
                    raise ValueError
                self.binding.llama_memory_clear(memory, True)
                model.reset()
            except Exception:
                raise SystemExit("Cannot clear the interrupted model context. Restart the peer.") from None
            self.cancelled = False
            raise EOFError from None


def operation_first(schema):
    """Change only the emission order in llama.cpp's object grammar."""
    fields = schema["properties"]
    action = fields["action"]
    variants = []
    for branch in action["anyOf"]:
        props = branch["properties"]
        if "op" not in branch["required"]:
            raise ValueError("Action must require op")
        # Dict updates retain the insertion position of an existing key.
        variants.append({**branch, "properties": {"op": props["op"], **props}})
    return {**schema, "properties": {**fields, "action": {**action, "anyOf": variants}}}


ANSWER_EXAMPLE = (
    'If recent observations already answer the question, finish now. '
    'For example, a timeout of 30 in span s9 could be answered with '
    '{"action":{"op":"finish","answer":"30","refs":["s9"]}}. '
    'Use the actual answer and span from the data below. If evidence is missing, inspect it.'
)


def with_answer_example(prompt):
    """Keep the final serialized state and all original policy bytes intact."""
    if "\n" not in prompt.removesuffix("\n"):
        return prompt
    start, state = prompt_state(prompt)
    if state.get("mode") != "ask" or not state.get("recent"):
        return prompt
    if len(prompt.encode()) + 1 + len(ANSWER_EXAMPLE.encode()) > 65536:
        return prompt
    return prompt[:start] + ANSWER_EXAMPLE + "\n" + prompt[start:]


def llama_backend(path, threads, batch_tokens=512, *, op_first=False, interrupt_eval=False, answer_example=False):
    import llama_cpp

    if interrupt_eval and getattr(llama_cpp, "__version__", None) != "0.3.19":
        raise SystemExit("Native interruption is tested only with llama-cpp-python 0.3.19.")

    with path.open("rb") as file:
        identity = hashlib.file_digest(file, "sha256").hexdigest()
    model = checked_runtime(llama_cpp.Llama)(
        model_path=str(path), n_ctx=16384, n_batch=batch_tokens, n_ubatch=batch_tokens,
        n_threads=threads, n_threads_batch=threads,
        n_gpu_layers=0, use_mmap=True, verbose=False)

    interrupt = NativeCancel(model, llama_cpp) if interrupt_eval else None

    def decide(request, checkpoint=None):
        schema = request["response_schema"]
        if op_first:
            schema = operation_first(schema)
        prompt = request["prompt"]
        if answer_example:
            prompt = with_answer_example(prompt)
        model.reset()
        model.checkpoint = checkpoint
        if interrupt is not None:
            interrupt.check = checkpoint
        try:
            answer = model.create_chat_completion(
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object", "schema": schema},
                max_tokens=request["max_tokens"], temperature=0)
        finally:
            # Never consult another request's socket on the next inference.
            model.checkpoint = None
            if interrupt is not None:
                interrupt.release(model)
        choice, = answer["choices"]
        if choice["finish_reason"] != "stop":
            raise ValueError
        text = choice["message"]["content"]
        if not isinstance(text, str) or len(text.encode()) > 65536:
            raise ValueError
        body = strict_object(text)
        if set(body) != {"action"} or not isinstance(body["action"], dict):
            raise ValueError
        return {"input_tokens": answer["usage"]["prompt_tokens"],
                "output_tokens": answer["usage"]["completion_tokens"], "action": body["action"]}

    return identity, decide


def handle(conn, profile, key, decide):
    conn.settimeout(5)
    if sys.platform.startswith("linux"):
        pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if pid <= 0 or uid != os.geteuid():
            return
    nonce = secrets.token_bytes(32)
    pair = exact(conn, 32) + nonce
    model = profile["model_sha256"]
    binding = model.encode("ascii") + struct.pack(">Q", profile["memory_mib"])
    conn.sendall(nonce + hmac.digest(key, HELLO + pair + binding, "sha256"))
    n, = struct.unpack(">I", exact(conn, 4))
    if n < 1 or n > 128 * 1024:
        return
    tag = exact(conn, 32)
    frame = exact(conn, n)
    if not hmac.compare_digest(hmac.digest(key, REQUEST + pair + frame, "sha256"), tag):
        return
    request = strict_object(frame.decode("utf-8"))
    if request["model"] != model or request["max_tokens"] != 4096:
        return
    checkpoint = connection_check(conn)
    checkpoint()
    decision = decide(request, checkpoint)
    checkpoint()
    output = json.dumps(decision, separators=(",", ":"), allow_nan=False).encode()
    if not 1 <= len(output) <= 65536:
        return
    conn.sendall(struct.pack(">I", len(output)) + hmac.digest(key, RESPONSE + pair + output, "sha256") + output)


def serve(directory, memory, model, decide, key):
    os.umask(0o077)
    directory.mkdir(mode=0o700)
    directory = directory.resolve(strict=True)
    path = directory / "peer.sock"
    profile = {"schema": "bolt.local/1", "socket": str(path), "model_sha256": model, "memory_mib": memory}
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen(1)
        profile_path = directory / "profile.json"
        with profile_path.open("x", encoding="ascii") as output:
            json.dump(profile, output)
        print(profile_path, flush=True)
        while True:
            conn, _ = listener.accept()
            with conn:
                try:
                    handle(conn, profile, key, decide)
                except (EOFError, OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError):
                    # Never echo prompts, results, credential material or library errors.
                    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New, private location outside the checkout")
    parser.add_argument("--memory-mib", type=int, required=True)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--batch-tokens", type=int, default=512,
                        help="Max prompt tokens per native evaluation (1–512, default 512). "
                             "Smaller batches check cancellation more often.")
    parser.add_argument("--interrupt-eval", action="store_true",
                        help="Experimental CPU abort callback with llama-cpp-python 0.3.19")
    parser.add_argument("--answer-example", action="store_true",
                        help="Try one local answer example on investigations with prior observations.")
    parser.add_argument("--operation-first", action="store_true",
                        help="Emit the operation name before its arguments in the local grammar.")
    model = parser.add_mutually_exclusive_group(required=True)
    model.add_argument("--fixture", action="store_true")
    model.add_argument("--gguf", type=Path)
    args = parser.parse_args()
    raw = os.environ.pop("BOLT_LOCAL_SECRET", "")
    if len(raw) != 64 or any(c not in "0123456789abcdef" for c in raw):
        parser.error("Set a private, random BOLT_LOCAL_SECRET for both peers.")
    if not 16 <= args.memory_mib <= 1048000 or not 1 <= args.threads <= 16:
        parser.error("Invalid memory or CPU allowance")
    if not 1 <= args.batch_tokens <= 512:
        parser.error("Use a prompt batch size of 1–512 tokens.")
    if args.fixture and (args.batch_tokens != 512 or args.operation_first or args.interrupt_eval or args.answer_example):
        parser.error("Model presentation and evaluation controls require --gguf.")
    if sys.platform.startswith("linux"):
        cap = args.memory_mib * 1048576
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    if args.fixture:
        identity, decide = FIXTURE, decide_fixture
    else:
        # Configure the numerical backends before importing the optional
        # runtime. Thread requests do not constitute an OS resource limit.
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["OMP_NUM_THREADS"] = str(args.threads)
        identity, decide = llama_backend(args.gguf.resolve(strict=True), args.threads,
                                         args.batch_tokens, op_first=args.operation_first,
                                         interrupt_eval=args.interrupt_eval, answer_example=args.answer_example)
    served = bytes.fromhex(raw)
    del raw
    serve(args.directory, args.memory_mib, identity, decide, served)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

#!/usr/bin/env python3
"""A user-started Bolt model peer. Reads one preinstalled GGUF or uses a fixture."""
import argparse
from contextlib import nullcontext
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import resource
import secrets
import select
import socket
import stat
import struct
import sys
import time

HELLO = b"bolt.local/1 hello\0"
REQUEST = b"bolt.local/1 request\0"
RESPONSE = b"bolt.local/1 response\0"
FIXTURE = hashlib.sha256(b"bolt.local/1 deterministic fixture").hexdigest()


def exact(conn, n, cache=None):
    chunks = bytearray()
    while len(chunks) < n:
        if cache is not None and cache.expiry is not None:
            # Partial frames cannot extend a previous client's retention.
            remaining = cache.remaining()
            if remaining is not None and remaining < 5:
                if not select.select([conn], [], [], remaining)[0]:
                    cache.clear()
        part = conn.recv(n - len(chunks))
        if not part:
            raise EOFError
        chunks.extend(part)
    return bytes(chunks)


def decide_fixture(request, _checkpoint=None):
    # The fixture only proposes the documented two-turn spelling exercise.
    # The state is one LF-delimited JSON object, optionally ending in LF.
    # U+2028 and U+2029 in a source string are part of the object.
    prompt = request["prompt"]
    end = len(prompt) - int(prompt.endswith("\n"))
    start = prompt.rfind("\n", 0, end) + 1
    ctx = strict_object(prompt[start:end])
    if ctx.get("permissions", {}).get("live"):
        if not ctx["recent"]:
            action = {"op": "inspect", "path": ".", "start": 1, "end": 10, "query": ""}
        else:
            action = {"op": "finish", "refs": [ctx["recent"][-1]["result"]["span"]],
                      "answer": "The local fixture inspected the project directory."}
    elif not ctx["recent"]:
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
        prefill = None

        def eval(self, tokens):
            if self.checkpoint is None:
                return super().eval(tokens)
            if self.prefill is not None:
                self.prefill.before_eval(len(tokens))
            # Preserve the native batch boundaries. These checks work even
            # when the optional in-evaluation CPU callback is unavailable.
            for start in range(0, len(tokens), self.n_batch):
                self.checkpoint()
                super().eval(tokens[start:start + self.n_batch])
            self.checkpoint()
            if self.prefill is not None:
                self.prefill.after_eval()
                self.prefill = None

    return LocalModel


def clear_context(binding, model):
    binding.llama_synchronize(model.ctx)
    memory = binding.llama_get_memory(model.ctx)
    if not memory:
        raise ValueError
    binding.llama_memory_clear(memory, True)
    model.reset()


class NativeCancel:
    """One CPU model, one in-flight request, one synchronous abort callback."""

    def __init__(self, model, binding):
        self.binding = binding
        self.check = None
        self.cancelled = False
        self.cache = None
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
                if self.cache is None:
                    clear_context(self.binding, model)
                else:
                    self.cache.clear()
            except Exception:
                raise SystemExit("Cannot clear the interrupted model context. Restart the peer.") from None
            self.cancelled = False
            raise EOFError from None


class PrefixSession:
    """A single ephemeral KV prefix. Only the authenticated exchange may use it."""

    TTL = 30

    def __init__(self, binding, model, identity, decide, *, op_first=False, action_layout=False):
        self.binding, self.model, self.identity, self.decide = binding, model, identity, decide
        self.op_first, self.action_layout = op_first, action_layout
        self.current = self.expiry = None
        self.retained = 0
        try:
            if (binding.llama_supports_gpu_offload() or binding.llama_model_has_encoder(model.model)
                    or not binding.llama_model_has_decoder(model.model)
                    or binding.llama_model_is_recurrent(model.model)
                    or binding.llama_model_is_hybrid(model.model)
                    or binding.llama_model_n_swa(model.model) != 0
                    or model.cache is not None or model.draft_model is not None
                    or not callable(binding.llama_synchronize)
                    or not callable(binding.llama_memory_seq_rm)
                    or not callable(binding.llama_memory_clear)):
                raise ValueError
            self.memory = binding.llama_get_memory(model.ctx)
            if not self.memory:
                raise ValueError
            self.check_range(0)
        except Exception:
            raise SystemExit("Prefix reuse requires a pinned CPU decoder with full KV history.") from None

    def check_range(self, length):
        # 0.3.19 guarantees a continuous sequence in [min, max], or -1, -1
        # for empty memory. Compare the native state with the Python cursor.
        if (type(length) is not int or type(self.model.n_tokens) is not int
                or self.model.n_tokens != length
                or self.binding.llama_memory_seq_pos_min(self.memory, 0) != (0 if length else -1)
                or self.binding.llama_memory_seq_pos_max(self.memory, 0) != length - 1):
            raise ValueError

    def clear(self):
        if self.current is None:
            return
        self.current = self.expiry = None
        self.retained = 0
        try:
            clear_context(self.binding, self.model)
            self.model.input_ids.fill(0)
            self.check_range(0)
        except Exception:
            raise SystemExit("Cannot clear the model prefix. Restart the peer.") from None

    def retain(self):
        self.expiry = time.clock_gettime(time.CLOCK_BOOTTIME) + self.TTL

    def remaining(self):
        if self.expiry is not None:
            remaining = self.expiry - time.clock_gettime(time.CLOCK_BOOTTIME)
            if remaining > 0:
                return remaining
            self.clear()
        return None

    def before_eval(self, count):
        # In the pinned decoder the first eval receives the actual prompt
        # suffix after native prefix removal. At least one token is evaluated.
        self.reused = self.model.n_tokens
        self.evaluated = count
        if not 0 <= self.reused <= self.retained or count < 1:
            raise ValueError
        if self.reused:
            self.check_range(self.reused)

    def after_eval(self):
        self.observed = self.reused + self.evaluated
        self.check_range(self.observed)

    def infer(self, request, checkpoint, pid, profile, key):
        if set(request) != {"model", "response_schema", "max_tokens", "cache_scope", "prompt"}:
            raise ValueError
        scope = request["cache_scope"]
        if (not isinstance(scope, str) or len(scope) != 32 or any(c not in "0123456789abcdef" for c in scope)
                or request["model"] != self.identity or type(request["max_tokens"]) is not int
                or not isinstance(request["response_schema"], dict)
                or not isinstance(request["prompt"], str) or len(request["prompt"].encode()) > 65536):
            raise ValueError
        schema = json.dumps(request["response_schema"], separators=(",", ":"), allow_nan=False)
        # Bind to this local key without retaining the scope or copying the key.
        owner = hmac.digest(key, b"bolt.local/1 prefix\0" + scope.encode("ascii"), "sha256")
        # Keep the exact incoming schema as part of the key. The peer's
        # immutable startup flags and presence of an example also determine
        # its emitted grammar. A fallback must not share the example slot.
        example = False
        if self.action_layout:
            original = request["prompt"]
            request = layout_request(request)
            example = request["prompt"] != original
        rendering = (self.op_first, self.action_layout, example)
        current = (os.getpid(), pid, profile["socket"], profile["memory_mib"], self.identity, owner,
                   rendering, schema)
        self.remaining()  # Recheck after the handshake, including elapsed suspend time.
        if self.current != current:
            self.clear()
        self.current = current
        self.expiry = self.observed = None
        self.check_range(self.retained)
        self.model.prefill = self
        try:
            decision = self.decide(request, checkpoint)
        finally:
            self.model.prefill = None
        prompt = decision["input_tokens"]
        output = decision["output_tokens"]
        if (type(prompt) is not int or not 1 <= prompt <= 16384 or self.observed != prompt
                or type(output) is not int or not 1 <= output <= request["max_tokens"]
                or prompt + output > 16384 or self.model.n_tokens < prompt):
            raise ValueError

        # Keep only the prompt. Generated tokens cannot become a cache hit.
        self.binding.llama_synchronize(self.model.ctx)
        if not self.binding.llama_memory_seq_rm(self.memory, 0, prompt, -1):
            raise ValueError
        self.model.n_tokens = prompt
        self.model.input_ids[prompt:].fill(0)
        self.check_range(prompt)
        self.retained = prompt
        decision["cached_input_tokens"] = self.reused
        return decision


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


def _ordered_fields(value):
    """Retain every branch, field and constraint. Only property emission order changes."""
    if isinstance(value, list):
        return [_ordered_fields(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {k: _ordered_fields(v) for k, v in value.items()}
    props = out.get("properties")
    if isinstance(props, dict):
        first = ("op", "base", "path", "start", "end", "query", "span", "old", "new", "replace", "answer", "refs")
        out["properties"] = {**{k: props[k] for k in first if k in props}, **props}
    return out


def render_action_layout(prompt, schema):
    """Append one bounded action example for a simple, isolated control state."""
    def example(**action):
        variants = schema["properties"]["action"]["anyOf"]
        if not any(set(branch["required"]) == set(action) and
                   branch["properties"]["op"]["enum"] == [action["op"]] for branch in variants):
            raise ValueError("No matching operation")
        return json.dumps(dict(action=action), separators=(",", ":"))

    # Never invent a file, select a winner among several handles, override
    # the controller's guidance or suggest edits during recovery.
    try:
        state = strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        if (not isinstance(state.get("recent"), list) or not isinstance(state.get("files"), list)
                or not isinstance(state.get("goal"), str)
                or set(state) != {"base", "checks", "continued", "files", "goal", "mode", "omissions",
                           "recent", "remaining_decisions", "remaining_edits"}
                or state["mode"] not in ("ask", "fix") or state["continued"] is not False
                or state["omissions"] != 0 or not re.fullmatch("r[0-9]+", state["base"])):
            return prompt, schema
        file, = state["files"]
        path = file["path"]
        if file["create"] is not False or not isinstance(path, str) or not path:
            return prompt, schema
        if not state["recent"]:
            form = example(op="inspect", path=path, start=1, end=0, query="")
            tail = "\nTo read file contents leave query empty, like this: " + form
        else:
            observation, = state["recent"]
            view = observation["result"]
            span = view["span"]
            if (observation["op"] != "inspect" or view["path"] != path or view["more"] is not False
                    or observation["base"] != state["base"] or view["base"] != state["base"]
                    or not re.fullmatch("s[1-9][0-9]*", span)):
                return prompt, schema
            if state["mode"] == "ask":
                form = example(op="finish", answer="<answer>", refs=[span])
                tail = "\nUse "+form+" if sufficient. No extra quote characters around a value.\n"+state["goal"]
            elif (file["editable"] is True and view["editable"] is True and state["remaining_edits"] != 0):
                form = example(op="change", base=state["base"],
                               edits=[dict(span=span, old="<exact text>", new="<replacement>")])
                tail = "\nTask: "+state["goal"]+"\nIf ready, edit the inspected source using "+form
            else:
                return prompt, schema
        size = len(tail.encode())
        if size <= 1024 and len(prompt.encode()) + size <= 65536:
            return prompt + tail, _ordered_fields(schema)
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
        pass
    return prompt, schema


def _project_spans(state):
    """Only exact current views can supply a decoder choice. Ignore arbitrary nested objects."""
    seen = {}
    base = state["base"]
    for entry in state["recent"]:
        if not isinstance(entry, dict) or entry.get("base") != base:
            continue
        result = entry.get("result")
        if not isinstance(result, dict):
            continue
        views = []
        if entry.get("op") == "inspect":
            views += [result, result.get("citation")]
            views.extend(result.get("ranges", [])[:8])
            views.extend(v.get("citation") for v in result.get("results", [])[:4] if isinstance(v, dict))
        elif entry.get("op") == "change":
            views.extend(result.get("fresh", [])[:8])
        for view in views:
            if (isinstance(view, dict) and view.get("base") == base
                    and isinstance(view.get("path"), str) and view["path"]
                    and isinstance(view.get("text"), str)
                    and isinstance(view.get("span"), str)
                    and re.fullmatch(r"s[1-9][0-9]{0,9}", view["span"])):
                ident = view["span"]
                writable = view.get("editable") is True
                seen[ident] = seen.get(ident, True) and writable
    return list(seen)[:16], [key for key in list(seen)[:16] if seen[key]]


def guide_actions(prompt, schema):
    """Narrow only llama.cpp's output grammar. Rust still validates every operation.

    The model's prompt, wire schema, checkpoint and token sequence do not depend
    on this mask. It is applied to a new schema object for each decode.
    """
    try:
        state = strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        permissions = state.get("permissions", {})
        write = permissions.get("project_edits")
        if (type(write) is not bool or permissions.get("live") is not False
                or permissions.get("host_commands") is not False
                or state.get("mode") != ("chat" if write else "ask")
                or state.get("continued") is not False or "addons" in state
                or not isinstance(state.get("recent"), list)
                or not isinstance(state.get("files"), list)
                or not isinstance(state.get("checks"), dict)
                or not re.fullmatch(r"r[0-9]{1,10}", state.get("base", ""))):
            return schema
        refs, edits = _project_spans(state)
        changed = write and state["base"] != "r0"
        # User-defined tools have their own input and authorization contract.
        # Never interpret their bodies as observations or generated grammar.
        original = schema["properties"]["action"]["anyOf"]
        if any("input" in branch["properties"] for branch in original):
            return schema
        guided = _ordered_fields(schema)
        options = guided["properties"]["action"]
        branches = []
        for branch in options["anyOf"]:
            props = branch["properties"]
            kind, = props["op"]["enum"]
            if kind == "inspect":
                if "path" in props:
                    # An empty path is a project search with zero line
                    # bounds. A file read is the other single-selector form.
                    lookup = dict(props, path={"type": "string", "enum": [""]},
                                  query={"type": "string", "minLength": 1, "maxLength": 160},
                                  start={"type": "integer", "enum": [0]},
                                  end={"type": "integer", "enum": [0]})
                    branches.append(dict(branch, properties=lookup))
                    props["path"] = {"type": "string", "minLength": 1}
                elif "path_contains" in props and state.get("catalog", {}).get("partial") is True:
                    pass
                else:
                    # A single range and literal suffice for this opt-in
                    # decoder. The unfiltered route retains compound actions.
                    continue
            elif kind == "finish":
                if not refs and not changed:
                    continue
                if refs:
                    props["refs"]["items"] = {"type": "string", "enum": refs}
                    props["refs"]["minItems"] = 0 if changed else 1
                    props["refs"]["maxItems"] = len(refs)
                else:
                    props["refs"]["maxItems"] = 0
            elif kind == "change":
                if not write or not edits or state.get("remaining_edits") == 0:
                    continue
                props["base"]["enum"] = [state["base"]]
                props["edits"]["minItems"] = 1
                props["edits"]["maxItems"] = len(edits)
                for shape in props["edits"]["items"]["anyOf"]:
                    shape["properties"]["span"]["enum"] = edits
            elif kind == "run":
                if (not write or props["name"]["enum"] != ["required"]
                        or not state["checks"].get("required")):
                    continue
            else:
                continue
            branches.append(branch)
        if any("path" in item["properties"] for item in branches):
            options["anyOf"] = branches
            return guided
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError):
        # Unknown protocol shape keeps the original controller grammar.
        pass
    return schema


def layout_request(request):
    prompt, schema = render_action_layout(request["prompt"], operation_first(request["response_schema"]))
    return dict(request, prompt=prompt, response_schema=schema)


def model_stamp(fd):
    s = os.fstat(fd)
    if not stat.S_ISREG(s.st_mode) or s.st_size < 4:
        raise ValueError
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def authenticate_model(path, pin):
    """Read the complete chosen file on each activation. A profile never replaces this check."""
    if pin is None:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest(), None
    fd, expected, checkpoint = pin
    if type(fd) is not int or fd < 0 or path != Path(f"/proc/self/fd/{fd}"):
        raise ValueError
    before = model_stamp(fd)
    checkpoint()
    # A new open file description retains the caller's offset. Keep the original
    # descriptor open throughout loading. There is no other filesystem lookup.
    with path.open("rb", buffering=0) as stream:
        if model_stamp(stream.fileno()) != before:
            raise ValueError
        left = before[2]
        digest = hashlib.sha256()
        block = memoryview(bytearray(256*1024))
        until_check = 8*1024*1024
        while left:
            n = stream.readinto(block[:min(left, len(block), until_check)])
            if not n:
                raise ValueError
            left -= n
            digest.update(block[:n])
            until_check -= n
            if until_check <= 0:
                checkpoint()
                until_check = 8*1024*1024
        if stream.read(1) or model_stamp(stream.fileno()) != before:
            raise ValueError
    actual = digest.hexdigest()
    checkpoint()
    if actual != expected or model_stamp(fd) != before:
        raise ValueError
    return actual, before


def llama_backend(path, threads, batch_tokens=512, *, op_first=False, interrupt_eval=False,
                  reuse_prefix=False, action_layout=False, guide=False, local_pin=None):
    if guide and action_layout:
        raise SystemExit("Select one experimental decoder presentation.")
    try:
        import llama_cpp
    except ImportError:
        if guide:
            raise SystemExit("Action guidance requires a CPU build of llama-cpp-python 0.3.19.") from None
        if action_layout:
            raise SystemExit("Action layout requires a CPU build of llama-cpp-python 0.3.19.") from None
        if reuse_prefix:
            raise SystemExit("Prefix reuse requires a CPU build of llama-cpp-python 0.3.19.") from None
        raise

    if guide and (getattr(llama_cpp, "__version__", None) != "0.3.19"
                  or getattr(llama_cpp, "llama_supports_gpu_offload", lambda: True)()):
        raise SystemExit("Action guidance requires a CPU build of llama-cpp-python 0.3.19.")
    if action_layout and (getattr(llama_cpp, "__version__", None) != "0.3.19"
                          or getattr(llama_cpp, "llama_supports_gpu_offload", lambda: True)()):
        raise SystemExit("Action layout requires a CPU build of llama-cpp-python 0.3.19.")
    if interrupt_eval and getattr(llama_cpp, "__version__", None) != "0.3.19":
        raise SystemExit("Native interruption is tested only with llama-cpp-python 0.3.19.")

    quiet = nullcontext()
    if reuse_prefix:
        if (not sys.platform.startswith("linux") or not hasattr(socket, "SO_PEERCRED")
                or not hasattr(time, "CLOCK_BOOTTIME")):
            raise SystemExit("Prefix reuse requires Linux peer process credentials.")
        if getattr(llama_cpp, "__version__", None) != "0.3.19":
            raise SystemExit("Prefix reuse requires a CPU build of llama-cpp-python 0.3.19.")
    if reuse_prefix or action_layout:
        # The single-request peer may silence both native and Python diagnostics
        # during model work. Never let a library error disclose a prompt.
        quiet = llama_cpp._utils.suppress_stdout_stderr(disable=False)

    identity, before = authenticate_model(path, local_pin)
    with quiet:
        model = checked_runtime(llama_cpp.Llama)(
            model_path=str(path), n_ctx=16384, n_batch=batch_tokens, n_ubatch=batch_tokens,
            n_threads=threads, n_threads_batch=threads,
            n_gpu_layers=0, use_mmap=True, verbose=False)

    if before is not None:
        try:
            local_pin[2]()
            if model_stamp(local_pin[0]) != before:
                raise ValueError
        except BaseException:
            model.close()
            raise
    interrupt = NativeCancel(model, llama_cpp) if interrupt_eval else None

    def decide(request, checkpoint=None):
        # PrefixSession renders before matching a scoped cache entry.
        if action_layout and not reuse_prefix:
            request = layout_request(request)
        schema = request["response_schema"]
        if op_first and not action_layout:
            schema = operation_first(schema)
        if guide:
            # Decoder-only selection. Retain and compare the actual input
            # token prefix under the unchanged incoming schema.
            schema = guide_actions(request["prompt"], schema)
        if not reuse_prefix:
            model.reset()
        model.checkpoint = checkpoint
        if interrupt is not None:
            interrupt.check = checkpoint
        try:
            with quiet:
                answer = model.create_chat_completion(
                    messages=[{"role": "user", "content": request["prompt"]}],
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
        usage = answer["usage"]
        if reuse_prefix and "total_tokens" in usage:
            if (type(usage["total_tokens"]) is not int
                    or usage["total_tokens"] != usage["prompt_tokens"] + usage["completion_tokens"]):
                raise ValueError
        return {"input_tokens": usage["prompt_tokens"],
                "output_tokens": usage["completion_tokens"], "action": body["action"]}

    if reuse_prefix:
        decide = PrefixSession(llama_cpp, model, identity, decide,
                               op_first=op_first, action_layout=action_layout)
        if interrupt is not None:
            interrupt.cache = decide
    return identity, decide


def handle(conn, profile, key, decide):
    cache = decide if isinstance(decide, PrefixSession) else None
    delivered = False
    try:
        delivered = exchange(conn, profile, key, decide, cache)
    finally:
        if cache is not None:
            if delivered:
                cache.retain()
            else:
                cache.clear()


def exchange(conn, profile, key, decide, cache):
    conn.settimeout(5)
    pid = None
    if sys.platform.startswith("linux"):
        pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if pid <= 0 or uid != os.geteuid():
            return
    nonce = secrets.token_bytes(32)
    pair = exact(conn, 32, cache) + nonce
    model = profile["model_sha256"]
    binding = model.encode("ascii") + struct.pack(">Q", profile["memory_mib"])
    conn.sendall(nonce + hmac.digest(key, HELLO + pair + binding, "sha256"))
    n, = struct.unpack(">I", exact(conn, 4, cache))
    if n < 1 or n > 128 * 1024:
        return
    tag = exact(conn, 32, cache)
    frame = exact(conn, n, cache)
    if not hmac.compare_digest(hmac.digest(key, REQUEST + pair + frame, "sha256"), tag):
        return
    request = strict_object(frame.decode("utf-8"))
    if request["model"] != model or request["max_tokens"] != 4096:
        return
    checkpoint = connection_check(conn)
    checkpoint()
    if cache is not None:
        if profile.get("reuse_prefix") is not True or pid is None:
            return
        decision = cache.infer(request, checkpoint, pid, profile, key)
    else:
        if profile.get("reuse_prefix") or "cache_scope" in request:
            return
        decision = decide(request, checkpoint)
    checkpoint()
    output = json.dumps(decision, separators=(",", ":"), allow_nan=False).encode()
    if not 1 <= len(output) <= 65536:
        return
    conn.sendall(struct.pack(">I", len(output)) + hmac.digest(key, RESPONSE + pair + output, "sha256") + output)
    return True


def serve(directory, memory, model, decide, key):
    os.umask(0o077)
    directory.mkdir(mode=0o700)
    directory = directory.resolve(strict=True)
    path = directory / "peer.sock"
    profile = {"schema": "bolt.local/1", "socket": str(path), "model_sha256": model, "memory_mib": memory}
    cache = decide if isinstance(decide, PrefixSession) else None
    if cache is not None:
        profile["reuse_prefix"] = True
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen(1)
        profile_path = directory / "profile.json"
        with profile_path.open("x", encoding="ascii") as output:
            json.dump(profile, output)
        print(profile_path, flush=True)
        while True:
            if cache is not None:
                listener.settimeout(cache.remaining())
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                if cache is None:
                    raise
                cache.clear()
                continue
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
    parser.add_argument("--reuse-prefix", action="store_true",
                        help="Retain one scoped prompt in native memory (Linux CPU, llama-cpp-python 0.3.19)")
    parser.add_argument("--operation-first", action="store_true",
                        help="Emit the operation name before its arguments in the local grammar.")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--guide-actions", action="store_true",
                        help="Experimental current action choices for Read only and Trusted chat "
                             "(CPU, llama-cpp-python 0.3.19).")
    layout.add_argument("--action-layout", action="store_true",
                        help="Experimental one-file read, cite and edit examples with operation-first grammar "
                             "(CPU, llama-cpp-python 0.3.19).")
    model = parser.add_mutually_exclusive_group(required=True)
    model.add_argument("--fixture", action="store_true")
    model.add_argument("--gguf", type=Path)
    args = parser.parse_args()
    if args.fixture and args.guide_actions:
        parser.error("--guide-actions requires --gguf.")
    if args.fixture and args.action_layout:
        parser.error("--action-layout requires --gguf.")
    if args.fixture and args.reuse_prefix:
        parser.error("--reuse-prefix requires --gguf.")
    raw = os.environ.pop("BOLT_LOCAL_SECRET", "")
    if len(raw) != 64 or any(c not in "0123456789abcdef" for c in raw):
        parser.error("Set a private, random BOLT_LOCAL_SECRET for both peers.")
    if not 16 <= args.memory_mib <= 1048000 or not 1 <= args.threads <= 16:
        parser.error("Invalid memory or CPU allowance")
    if not 1 <= args.batch_tokens <= 512:
        parser.error("Use a prompt batch size of 1–512 tokens.")
    if args.fixture and (args.batch_tokens != 512 or args.operation_first or args.interrupt_eval):
        parser.error("Prompt batch, grammar and evaluation controls require --gguf.")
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
                                         interrupt_eval=args.interrupt_eval, reuse_prefix=args.reuse_prefix,
                                         action_layout=args.action_layout, guide=args.guide_actions)
    served = bytes.fromhex(raw)
    del raw
    serve(args.directory, args.memory_mib, identity, decide, served)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        if "--reuse-prefix" in sys.argv or "--action-layout" in sys.argv:
            raise SystemExit("The private model peer stopped unexpectedly.") from None
        raise

"""Select a conservative subset of the alpha.10 decoder grammar for Sandboxed requests.

Model input, cached schema identity, controller actions and token counts are
unchanged. This can save wasted decisions. It cannot authorize an operation.
"""
from hashlib import sha256
import json
from pathlib import Path
import re

PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
SCHEMA = "d27b4c79f10ffd51578ce5131f69412e55379fba1258d88c73fad48506eb3c81"
PREFIX = "e2109d3f520bdc63fffcb4db2b2fc2f9b2e276f87132b79856ae893a9c1cd789"
INSTRUCTIONS = ("a49f76e29df1dcfdea66d00d9555e022d5b59b0a988abbbb1f5532312b1e5a14",
                "6c2640c0dadb3d4525f641672392f6ffc93a52a40c5f133db6a0dbd9283d2bff")
KEYS = {"continued", "instructions", "mode", "permissions", "project", "goal", "base", "checks", "recent",
        "files", "omissions", "remaining_decisions", "remaining_edits"}


def require(ok):
    if not ok:
        raise ValueError("Unsupported local sandbox frame")


def fingerprint(text):
    return sha256(text.encode()).hexdigest()


def bounds(peer, prompt, schema):
    require(prompt.endswith("\n") and len(prompt.encode()) <= 65536)
    prefix, tail = prompt[:-1].rsplit("\n", 1)
    require(fingerprint(prefix) == PREFIX)
    state = peer.strict_object(tail)
    auth = state["permissions"]
    write = auth["private_edits"]
    require(set(state) == KEYS and type(write) is bool and len(auth) == 5 and auth["live"] is True
            and auth["sandboxed"] is True and auth["project_edits"] is auth["host_commands"] is False
            and state["mode"] == ("chat" if write else "ask") and state["continued"] is False
            and fingerprint(state["instructions"]) == INSTRUCTIONS[write]
            and state["checks"] == dict(required=None, baseline=None, candidate=None)
            and type(state["omissions"]) is int and state["omissions"] == 0
            and type(state["files"]) is list and type(state["recent"]) is list
            and isinstance(state["goal"], str) and state["goal"].strip() and isinstance(state["project"], str)
            and re.fullmatch("r[0-9]{1,10}", state["base"]))
    for limit in ("remaining_edits", "remaining_decisions"):
        n = state[limit]
        require(n is None or (type(n) is int and n >= 0))
    require(fingerprint(json.dumps(schema, ensure_ascii=False, sort_keys=True,
                                   allow_nan=False, separators=(",", ":"))) == SCHEMA)
    return state, write


def observations(state):
    opened = {}
    for entry in state["files"]:
        require(set(entry) == {"copy", "editable", "opened", "path", "private"}
                and all(type(entry[k]) is bool for k in ("private", "opened", "editable"))
                and all(isinstance(entry[k], str) and entry[k] for k in ("copy", "path")))
        if entry["opened"]:
            identity = entry["path"], entry["copy"]
            require(identity not in opened)
            opened[identity] = entry["editable"]
    current = {}
    completed = False
    for event in state["recent"]:
        if not isinstance(event, dict) or event.get("base") != state["base"]:
            continue
        result = event.get("result")
        if not isinstance(result, dict):
            continue
        if event.get("op") in {"change", "run"}:
            completed |= result.get("sandboxed") is True
            continue
        if event.get("op") != "inspect" or result.get("base") != state["base"]:
            continue
        key = (result.get("path"), result.get("copy"))
        name = result.get("span")
        if (key in opened and isinstance(result.get("text"), str) and isinstance(name, str)
                and re.fullmatch(r"s[1-9][0-9]{0,9}", name) and result.get("new_file") is False
                and type(result.get("editable")) is bool):
            require(name not in current or current[name] == (key, result["editable"]))
            current[name] = (key, result["editable"])
    return list(current), [s for s, (k, can) in current.items() if can and opened[k]], completed, bool(opened)


def narrow(peer, prompt, schema):
    try:
        state, write = bounds(peer, prompt, schema)
        refs, editable, completed, opened = observations(state)
        result = peer._ordered_fields(schema)
        action = result["properties"]["action"]
        keep = []
        for item in action["anyOf"]:
            props = item["properties"]
            op, = props["op"]["enum"]
            if op == "inspect" and "path" in props:
                # A folder listing and a file span use the same selector.
                props["path"]["minLength"] = 1
            elif op == "discover":
                props["name"]["enum"] = ["workspace", "tools"]
            elif op == "finish":
                # An early stop is preferable to forcing an arbitrary read.
                # If evidence is missing Rust will withhold the answer.
                props["refs"]["maxItems"] = len(refs)
                if refs:
                    props["refs"]["items"]["enum"] = refs
                    props["refs"]["minItems"] = 0 if completed else 1
            elif op == "change" and write and editable and state["remaining_edits"] != 0:
                props["base"]["enum"] = [state["base"]]
                edits = props["edits"]
                edits["minItems"] = 1
                edits["maxItems"] = len(editable)
                for shape in edits["items"]["anyOf"]:
                    shape["properties"]["span"]["enum"] = editable
            elif op == "run" and write and opened and props["name"].get("enum") == ["sandbox"]:
                pass
            else:
                continue
            keep.append(item)
        action["anyOf"] = keep
        return result
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, RecursionError):
        return schema


def install(peer):
    require(sha256(Path(peer.__file__).read_bytes()).hexdigest() == PEER)
    base = peer.checked_runtime

    def runtime(binding):
        class Decoder(base(binding)):
            def create_chat_completion(self, **kwargs):
                fmt = kwargs.get("response_format")
                messages = kwargs.get("messages")
                if (isinstance(fmt, dict) and fmt.get("type") == "json_object" and "schema" in fmt
                        and type(messages) is list and len(messages) == 1 and isinstance(messages[0], dict)
                        and messages[0].get("role") == "user"):
                    masked = narrow(peer, messages[0].get("content"), fmt["schema"])
                    if masked is not fmt["schema"]:
                        kwargs["response_format"] = dict(fmt, schema=masked)
                return super().create_chat_completion(**kwargs)
        return Decoder

    peer.checked_runtime = runtime

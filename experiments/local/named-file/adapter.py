"""Constrain the CPU decoder on a fresh Sandboxed request naming one path.

The decoder still chooses the tool, the source line and all new text. There
is no tool invocation, proposal translation, goal classifier or prompt edit.
No match changes the controller's authority, scope or evidence.
"""
from hashlib import sha256
import json
from pathlib import Path
import posixpath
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


# Keep punctuation in titles or unrelated code from looking like a path.
# Ambiguous or quoted-with-spaces names keep the ordinary action schema.
PATH = re.compile(
    r"""(?:^|[\s("'`])(?P<name>(?:/|(?:\.\./)+|\./)"""
    r"""(?:[a-zA-Z0-9_][a-zA-Z0-9._-]*/)*[a-zA-Z0-9_][a-zA-Z0-9._-]*"""
    r"""\.(?:py|pyi|ts|js|jsx|tsx|mjs|cjs|rs|go|java|rb|cs|c|cpp|h|hpp|md|toml))"""
    r"""(?=$|[)]?[.,:;!?]?(?:[\s"'`]|$))"""
)
OBS = {"base", "copy", "editable", "end", "more", "new_file", "path", "span", "start", "text"}
ENTRY = {"path", "copy", "opened", "private", "editable"}


def target(goal):
    result = PATH.findall(goal)
    require(1 <= len(result) <= 8 and len(set(result)) == 1 and len(result[0]) <= 240)
    # Decline any other slash, including a URL, second path or fragment.
    require("/" not in PATH.sub("", goal))
    return result[0]


def changes(text):
    require(isinstance(text, str) and 0 < len(text.encode()) <= 2048 and "<|" not in text)
    lines = text.replace("\r\n", "\n").split("\n")
    require(len(lines) <= 33)
    choices = []
    for line in lines:
        require(all(c == "\t" or c.isprintable() for c in line))
        if line.strip() and len(line.encode()) <= 256 and text.count(line) == 1:
            choices.append(line)
    require(1 <= len(choices) <= 16)
    return choices


def focus(state, write):
    name = target(state["goal"])
    project = state["project"]
    require(project.startswith("/") and not project.startswith("//")
            and posixpath.normpath(project) == project
            and state["remaining_decisions"] != 0 and "<|" not in state["goal"])
    if state["files"] == [] and state["recent"] == []:
        require(state["base"] == "r0")
        return name, None, []
    entry, = state["files"]
    recent = state["recent"]
    require(1 <= len(recent) <= 2)
    changed = len(recent) == 2
    path = posixpath.normpath(posixpath.join(project, name))
    require(set(entry) == ENTRY and entry["path"] == path and entry["opened"] is True
            and type(entry["editable"]) is bool and entry["private"] is changed
            and type(entry["copy"]) is str and entry["copy"])
    event = recent[0]
    require(set(event) == {"op", "base", "result"} and event["op"] == "inspect" and event["base"] == "r0")
    view = event["result"]
    require(set(view) == OBS and view["base"] == event["base"]
            and view["new_file"] is view["more"] is False and view["path"] == path
            and view["copy"] == entry["copy"] and view["editable"] is entry["editable"]
            and type(view["start"]) is int and view["start"] == 1
            and type(view["end"]) is int and 1 <= view["end"] <= 100
            and re.fullmatch(r"s[1-9][0-9]{0,9}", view["span"])
            and type(view["text"]) is str and len(view["text"].splitlines()) == view["end"])
    if changed:
        edit = recent[1]
        result = edit["result"]
        require(write and entry["editable"] and set(edit) == {"op", "base", "result"}
                and edit["op"] == "change" and edit["base"] == result["base"] == state["base"] == "r1"
                and set(result) == {"base", "changed", "note", "patch_bytes", "sandboxed"}
                and result["sandboxed"] is True and result["changed"] == [entry["copy"]]
                and type(result["patch_bytes"]) is int and result["patch_bytes"] > 0)
        # Old spans cannot support the next answer. Discovery still allows
        # a request for further work to return to the general presentation.
        return None, None, []
    require(state["base"] == "r0")
    can_edit = write and entry["editable"] and state["remaining_edits"] != 0
    return None, view["span"], changes(view["text"]) if can_edit else []


def narrow(peer, prompt, schema):
    try:
        state, write = bounds(peer, prompt, schema)
        path, span, choices = focus(state, write)
        result = peer._ordered_fields(schema)
        action = result["properties"]["action"]
        keep = []
        for item in action["anyOf"]:
            props = item["properties"]
            op, = props["op"]["enum"]
            if op == "inspect" and path and "path" in props:
                for k, v in dict(path=path, start=1, end=0, query="").items():
                    props[k]["enum"] = [v]
            elif op == "discover":
                props["name"]["enum"] = ["tools", "workspace"]
            elif op == "finish":
                refs = props["refs"]
                refs["maxItems"] = refs["minItems"] = int(span is not None)
                if span:
                    refs["items"]["enum"] = [span]
            elif op == "change" and choices:
                props["base"]["enum"] = [state["base"]]
                items = props["edits"]
                items["minItems"] = items["maxItems"] = 1
                form, = [spec for spec in items["items"]["anyOf"] if "old" in spec["properties"]]
                form["properties"]["span"]["enum"] = [span]
                form["properties"]["old"]["enum"] = choices
                items["items"] = form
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

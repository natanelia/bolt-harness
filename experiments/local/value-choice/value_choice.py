"""Experimental local presentation for one exact assignment. No project I/O."""
from dataclasses import dataclass
import json
import re


# Deliberately a tiny text operation. No eval, interpolation, escapes or coercion.
NUMBER = re.compile(r"(?:0|-?[1-9][0-9]{0,14})")
PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_ .:/+-]{0,127}")
# Keep the unbounded whitespace disjoint from every token. A malformed,
# space-padded assignment must not cause nested retries in the regex.
LEFT = r"""[A-Za-z_][A-Za-z0-9_]*[ \t]*=[ \t]*(?P<token>-?[0-9]{1,15}|'[^']{1,128}'|"[^"]{1,128}")"""
PYTHON = re.compile(r"[ \t]*" + LEFT + r"[ \t]*")
JAVASCRIPT = re.compile(r"[ \t]*(?:export[ \t]+)?(?:const|let|var)[ \t]+" + LEFT + r"[ \t]*(?:;[ \t]*)?")

# A schema can advertise paired completion on a turn where it is forbidden.
# The exact, top-level response cue from src/guidance.rs is mandatory too.
CITE = (
    "When the evidence answers the question, finish now. Match the requested format. "
    "A string's value excludes its surrounding code quotes. Cite the span ID, e.g. "
    '{"action":{"op":"finish","answer":"<answer>","refs":["@"]}}.'
)
PAIR = (
    'For a question answer with {"action":{"op":"finish","answer":"<answer>","refs":["@"]}}. '
    "Only if the entire request is one exact edit on this line, change and finish on success with "
    '{"action":{"op":"change","base":"r0","edits":[{"span":"@","old":"<exact substring>",'
    '"new":"<replacement>"}],"finish":"<brief summary>"}}. '
    "No checks selected. Omit finish when more work is needed."
)
READ = (
    'To answer with just the unquoted value and its citation use {"action":{"op":"cite_value","span":"@"}}. '
)
EDIT = (
    'Only if the entire request is to edit this value use {"action":{"op":"set_value","span":"@",'
    '"value":"<new value>","finish":"<brief summary>"}}. This finishes on success. No checks selected. '
)
FIELDS = {"goal", "mode", "continued", "files", "omissions", "permissions", "checks", "base",
          "remaining_decisions", "remaining_edits", "recent", "response"}
TEXT = {"type": "string"}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def require(valid):
    if not valid:
        raise ValueError("Ineligible value choice")


def object_of(**props):
    return dict(type="object", additionalProperties=False, properties=props, required=list(props))


def enum(value):
    return dict(type="string", enum=[value])


def shape(obj, keys):
    require(set(obj) == {"type", "properties", "required", "additionalProperties"}
            and obj["type"] == "object" and obj["additionalProperties"] is False
            and set(obj["properties"]) == keys and sorted(obj["required"]) == sorted(keys))
    return obj["properties"]


def grammar(schema, span, write):
    """Only extend a grammar already narrowed by the pinned peer, after operation-first."""
    action = shape(schema, {"action"})["action"]
    require(set(action) == {"anyOf"})
    branches = action["anyOf"]
    by_name = {}
    for branch in branches:
        props = branch["properties"]
        name, = props["op"]["enum"]
        require(name in ("finish", "inspect", "change") and props["op"] == enum(name))
        if name == "inspect":
            shape(branch, {"op", "path", "start", "end", "query"})
        by_name.setdefault(name, []).append(branch)
    require(len(by_name["inspect"]) == 2 and len(by_name.get("change", [])) == 2 * write)
    finish, = by_name["finish"]
    fields = shape(finish, {"op", "refs", "answer"})
    require(fields["answer"] == TEXT and fields["refs"] ==
            dict(type="array", items=enum(span), minItems=1, maxItems=1))
    aliases = [object_of(op=enum("cite_value"), span=enum(span))]
    if write:
        paired, = (b for b in by_name["change"] if "finish" in b["properties"])
        ordinary, = (b for b in by_name["change"] if b is not paired)
        shape(ordinary, {"op", "base", "edits"})
        fields = shape(paired, {"op", "base", "edits", "finish"})
        edits = fields["edits"]
        require(fields["base"] == enum("r0") and fields["finish"]["type"] == "string"
                and set(fields["finish"]) == {"type", "description"}
                and set(edits) == {"type", "items", "minItems", "maxItems"}
                and set(edits["items"]) == {"anyOf"}
                and edits["type"] == "array" and edits["minItems"] == edits["maxItems"] == 1)
        exact, = edits["items"]["anyOf"]
        shape(exact, {"span", "old", "new"})
        require(exact["properties"] == dict(span=enum(span), old=TEXT, new=TEXT))
        aliases.append(object_of(op=enum("set_value"), span=enum(span), value=TEXT, finish=TEXT))
    return dict(schema, properties=dict(action={"anyOf": [*branches, *aliases]}))


@dataclass(frozen=True)
class Offer:
    prompt: str
    schema: dict
    span: str
    write: bool
    line: str
    start: int
    end: int
    quoted: bool

    def expand(self, action):
        """Consume an explicit alias in this decode only. Ordinary actions pass through."""
        op = action.get("op")
        if op not in ("cite_value", "set_value"):
            return action
        require(action.get("span") == self.span)
        old_value = self.line[self.start:self.end]
        if op == "cite_value":
            require(set(action) == {"op", "span"})
            return dict(op="finish", refs=[self.span], answer=old_value)
        require(self.write and set(action) == {"op", "span", "value", "finish"})
        value, summary = action["value"], action["finish"]
        require(isinstance(value, str) and (PLAIN if self.quoted else NUMBER).fullmatch(value)
                and value != old_value and isinstance(summary, str) and summary.strip()
                and summary.isprintable() and len(summary.encode()) <= 512)
        updated = self.line[:self.start] + value + self.line[self.end:]
        require(len(updated.encode()) <= 1024)
        edit = dict(span=self.span, old=self.line, new=updated)
        return dict(op="change", base="r0", edits=[edit], finish=summary)


def project(state):
    """Validate the controller's current observation without reading user intent."""
    write = state["permissions"]["project_edits"]
    require(type(write) is bool and state["permissions"] ==
            dict(project_edits=write, live=False, host_commands=False))
    require(state["permissions"]["live"] is False and state["permissions"]["host_commands"] is False)
    require(set(state) == FIELDS | ({"instructions"} if write else set())
            and isinstance(state["goal"], str) and (not write or isinstance(state["instructions"], str))
            and state["mode"] == ("chat" if write else "ask") and state["continued"] is False
            and type(state["omissions"]) is int and state["omissions"] == 0
            and state["base"] == "r0" and state["checks"] ==
            dict(required=None, baseline=None, candidate=None))
    for key in ("remaining_decisions", "remaining_edits"):
        n = state[key]
        require(n is None or (type(n) is int and n >= (1 if write or key == "remaining_decisions" else 0)))
    observation, = state["recent"]
    view = observation["result"]
    require(set(observation) == {"op", "base", "result"} and observation["op"] == "inspect"
            and observation["base"] == view["base"] == state["base"])
    require(set(view) == {"base", "editable", "end", "more", "new_file", "path", "span", "start", "text"}
            and type(view["start"]) is type(view["end"]) is int and view["start"] == view["end"] > 0
            and view["editable"] is write and view["new_file"] is False and type(view["more"]) is bool
            and len(view["text"].encode()) <= 1024 and re.fullmatch(r"s[1-9][0-9]{0,9}", view["span"]))
    require(isinstance(state["files"], list) and len({f["path"] for f in state["files"]}) == len(state["files"]))
    for f in state["files"]:
        require(set(f) == {"path", "editable", "create", "bytes"} and f["create"] is False
                and type(f["bytes"]) is int and f["bytes"] >= 0 and type(f["editable"]) is bool
                and (write or not f["editable"]) and f["path"].isprintable()
                and not any(part in ("", ".", "..") for part in f["path"].split("/"))
                and "\\" not in f["path"] and ":" not in f["path"])
    file, = (f for f in state["files"] if f["path"] == view["path"])
    require(file["editable"] is write and file["bytes"] >= len(view["text"].encode()))
    return view, write


def prepare(peer, prompt, schema):
    """Return None on any unsupported input. Never use the goal to pick an operation or value."""
    try:
        require(prompt.endswith("\n") and len(prompt.encode()) <= 65536)
        state = peer.strict_object(prompt[:-1].rsplit("\n", 1)[-1])
        view, write = project(state)
        span = view["span"]
        require(peer._project_spans(state) == ([span], [span] if write else []))
        expected = (PAIR if write else CITE).replace("@", span)
        tail = '"response":' + compact(expected) + "}\n"
        require(state["response"] == expected and prompt.endswith(tail))
        text = view["text"]
        line = text[:-2] if text.endswith("\r\n") else text.removesuffix("\n")
        path = view["path"]
        require(path.endswith((".py", ".js", ".ts")))
        match = (PYTHON if path.endswith(".py") else JAVASCRIPT).fullmatch(line)
        require(match)
        token = match["token"]
        quoted = token[0] in "\"'"
        if quoted:
            require(token[-1] == token[0] and PLAIN.fullmatch(token[1:-1]))
        else:
            require(NUMBER.fullmatch(token))
        cue = READ + (EDIT if write else "") + "Otherwise use the ordinary actions."
        cue = cue.replace("@", span)
        rendered = prompt[:-len(tail)] + '"response":' + compact(cue) + "}\n"
        require(len(rendered.encode()) < len(prompt.encode()))
        return Offer(rendered, grammar(schema, span, write), span, write, line,
                     match.start("token") + int(quoted), match.end("token") - int(quoted), quoted)
    except (AttributeError, IndexError, KeyError, RecursionError, TypeError, ValueError):
        return None

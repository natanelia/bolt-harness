"""Experimental action presentation for a single inspected range. No executables, policy or file I/O."""
from dataclasses import dataclass
import re

import adapter as full

require = full.require
# Limit a replacement to a single ordinary token. No interpolation into grammar strings.
WORD = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
TIME = re.compile(r"[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?")
EDIT = re.compile(r"\b(?:change|substitute|update|set|swap|fix|replace|modify|adjust|raise|increase|"
                  r"reduce|decrease|rename|switch|move|correct|bump|edit|lower|double)\b", re.I)
QUESTION = re.compile(r"\?|\b(?:what|where|which|whether|when|why|how|tell|explain|identify|cite|"
                      r"show|describe|find|list|inspect|report|read|review|would|might|should|if|"
                      r"don't|do not|n't|never|no|only asking)\b", re.I)


def presentation(goal, writable):
    # An apparent question can reduce the offer. Wording alone cannot create
    # permission. This language heuristic is not a universal intent detector.
    text = full.MARK.sub(" ", goal)
    if not writable or QUESTION.search(text):
        return "answer"
    return "replace" if EDIT.search(text) else "answer"


def fields(operation):
    types = {"line": "integer"}
    if operation == "replace":
        types.update(old="string", new="string")
    else:
        types.update(value="string")
    action = dict(type="object", properties={k:dict(type=v) for k,v in types.items()},
                  required=list(types), additionalProperties=False)
    return dict(type="object", properties={"action":action}, required=["action"], additionalProperties=False)


def token_change(text, old, new):
    require(all(type(s) is str and 1 <= len(s) <= 80 and s.isascii() for s in (old, new)))
    require(old != new and any(typ.fullmatch(old) and typ.fullmatch(new) for typ in (WORD, NUMBER, TIME)))
    require(full.safe_line(text))
    matches = []
    for i in range(len(text)):
        if not text.startswith(old, i):
            continue
        left, right = text[:i], text[i+len(old):]
        if any(ch.isalnum() or ch in ("_", "$") for ch in (left[-1:],right[:1])):
            continue
        if not WORD.fullmatch(old) and (left[-1:] in (".", ":", "-") or right[:1] in (".", ":")):
            continue
        matches.append((left, right))
        require(len(matches) == 1)
    require(matches)
    left, right = matches[0]
    return left + new + right


@dataclass(frozen=True)
class Selection:
    source: full.Offer
    operation: str
    prompt: str
    original: str

    def render(self, request):
        return dict(request, prompt=self.prompt, response_schema=fields(self.operation))

    def translate(self, value):
        require(type(value) is dict)
        source = self.source
        line = value.get("line")
        require(type(line) is int and source.first <= line < source.first+len(source.lines))
        i = line-source.first
        raw = source.lines[i]
        require(raw.strip())
        if self.operation == "answer":
            word = value.get("value")
            require(set(value) == {"line","value"} and full.safe_line(word)
                    and word.strip() == word and word and word in raw)
            return dict(op="finish", refs=[source.span], answer=f"{word} {source.name}:{line}")
        require(self.operation == "replace" and source.writable and not source.changed
                and set(value) == {"line","old","new"})
        replacement = token_change(raw, value["old"], value["new"])
        require(full.safe_line(replacement))
        # When a complete line repeats, use the entire exact observation as
        # the preimage. Never resolve an ambiguous match outside this handle.
        if self.original.find(raw) == self.original.rfind(raw):
            before, after = raw, replacement
        else:
            parts = self.original.splitlines(keepends=True)
            require(len(parts) == len(source.lines) and parts[i].rstrip("\r\n") == raw)
            before = self.original
            parts[i] = replacement + parts[i][len(raw):]
            after = "".join(parts)
        return dict(op="change", base="r0", edits=[dict(span=source.span, old=before, new=after)])


def present(peer, request):
    offer = full.present(peer, request)
    if not offer or offer.changed:
        return offer
    state = peer.strict_object(request["prompt"][:-1].rsplit("\n", 1)[1])
    original = state["recent"][0]["result"]["text"]
    goal = state["goal"]
    op = presentation(goal, offer.writable)
    numbered = {str(offer.first+i):line for i,line in enumerate(offer.lines)}
    if op == "answer":
        command = ('Read only. Select the source line that answers the question. '
                   'Copy the exact relevant value without surrounding quotes. '
                   'Reply {"action":{"line":N,"value":"answer"}}. The citation is automatic.')
    else:
        command = ('Propose a private change to one word, number or time. '
                   'Copy old exactly, omit surrounding quotes. The controller preserves the rest. '
                   'Reply {"action":{"line":N,"old":"original","new":"replacement"}}.')
    prompt = (full.RULES + command + ' N is the source line. Use 0 if unsure.'
              + "\nSource " + offer.name + " by line: " + full.compact(numbered)
              + "\nDeveloper request: " + full.compact(goal) + "\n")
    if len(prompt.encode()) >= len(request["prompt"].encode()):
        return None
    return Selection(offer, op, prompt, original)

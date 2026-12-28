#!/usr/bin/env python3
"""Test requiring a new inspection to edit again after a successful replacement.

This is an opt-in offline development experiment. It never chooses to finish,
synthesizes a tool call, changes permissions, or reads an expected answer.
The checked-in PTY trial and local peer stay pinned to the earlier controls.
"""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
SOURCE = HERE.with_name("bench_opening.py")
spec = spec_from_file_location("opening_after_edit", SOURCE)
trial = module_from_spec(spec)
spec.loader.exec_module(trial)
trial.require(trial.lab.sha(SOURCE) == "0b892a3a3751f3a12ab6bc4a7ec5024dcb75feae0c0e01ea1961e0a5fb357949",
              "Opening protocol changed")
trial.HERE = HERE
baseline = trial.config


def config(arm):
    return dict(baseline(arm), schema="bolt.after-edit/1", opening=trial.lab.sha(SOURCE),
                inspect_again=arm == "choices")


def after_edit(state, schema):
    """Subtract only change and only for this decode. Preserve all other branches."""
    try:
        if (state["mode"] != "chat" or state["continued"] is not False
                or state["permissions"] != dict(project_edits=True, live=False, host_commands=False)
                or state["checks"]["required"] is not None or "addons" in state):
            return schema
        last = state["recent"][-1]
        current = last["result"]
        if (last["op"] != "change" or last["base"] != state["base"] or state["base"] == "r0"
                or current["base"] != last["base"] or not current["changed"]
                or not current["patch_bytes"] or not current["fresh"] or "rejected" in current):
            return schema
        properties = schema["properties"]
        options = properties["action"]
        variants = options["anyOf"]
        names = [item["properties"]["op"]["enum"] for item in variants]
        if not all([key] in names for key in ("change", "finish", "inspect")):
            return schema
        kept = [branch for branch, name in zip(variants, names) if name != ["change"]]
        return dict(schema, properties=dict(properties, action=dict(options, anyOf=kept)))
    except (AttributeError, KeyError, IndexError, TypeError):
        return schema


def arm():
    sys.path.insert(0, str(trial.lab.PEER.parent))
    import peer
    guide = peer.guide_actions

    def guided(prompt, schema):
        offered = guide(prompt, schema)
        if offered is schema:
            return schema
        state = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        return after_edit(state, offered)

    peer.guide_actions = guided


trial.config = config

if __name__ == "__main__":
    if sys.argv[1:3] == ["--serve", "choices"]:
        arm()
    trial.main()

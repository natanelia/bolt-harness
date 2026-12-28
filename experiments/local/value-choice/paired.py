#!/usr/bin/env python3
"""Offline cold-peer study. Preserve the published alpha.10 controller, cases and grader."""
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve()
SCRIPTS = HERE.parents[3] / "scripts"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(SCRIPTS))
import value_peer

PROTOCOL = "741b3b793faf8c6b51b14cc74cf876252b2696fb959bb27bf0f6e877df97c20a"
if sha256((SCRIPTS / "bench_release_decodes.py").read_bytes()).hexdigest() != PROTOCOL:
    raise SystemExit("Unexpected release experiment")

spec = spec_from_file_location("_value_release_driver", SCRIPTS / "bench_release_decodes.py")
source = module_from_spec(spec)
spec.loader.exec_module(source)
driver = source.driver

lab, require = driver.lab, driver.require
original_config, original_check, original_summary = driver.config, driver.check, driver.summary
original_trial = driver.project.trial
TRACE = "presentation.jsonl"
driver.HERE = HERE
driver.ARMS = ("usual", "value")
driver.ORDER = tuple((n, t, "value" if arm == "inspect_again" else arm) for n, t, arm in driver.ORDER)


def config(scripted):
    return dict(original_config(scripted), schema="bolt.value-choice/1", parent=PROTOCOL,
                adapter=lab.sha(HERE.with_name("value_choice.py")),
                bridge=lab.sha(HERE.with_name("value_peer.py")), order=driver.ORDER,
                presentation="eligibility only" if scripted else "guided vs local value choices")


def trace(item):
    # This subprocess works in a fresh, private directory for precisely one
    # synthetic project. Never log any prompt text, authority or generated value.
    with Path(TRACE).open("ab") as stream:
        stream.write(driver.wire(item))


def serve(arm):
    require(arm in (*driver.ARMS, "scripted"), "Unexpected presentation")
    peer = value_peer.load_peer()
    sys.modules["peer"] = peer
    if arm == "scripted":
        # Both scripted arms exercise eligibility without using aliases or
        # simulating a model. The ordinary reference decisions remain intact.
        original = peer.serve

        def probe(directory, memory, model, decide, key):
            def inspect(request, checkpoint):
                schema = peer.guide_actions(request["prompt"], peer.operation_first(request["response_schema"]))
                value_peer.present(peer, request["prompt"], schema, True, trace)
                return decide(request, checkpoint)

            return original(directory, memory, model, inspect, key)

        peer.serve = probe
    else:
        value_peer.install(peer, enabled=arm == "value", trace=trace)
    driver.trial.serve("scripted" if arm == "scripted" else "choices")


def trial(binary, home, *args):
    row = original_trial(binary, home, *args)
    raw = (home.parent / TRACE).read_bytes()
    require(0 < len(raw) < 4096, "Unexpected presentation log")
    notes = []
    for record in map(json.loads, raw.splitlines()):
        if "expanded" in record:
            require(set(record) == {"expanded"} and notes and "expanded" not in notes[-1], "Bad expansion log")
            notes[-1].update(record)
        else:
            notes.append(dict(record))
    row["presentation"] = notes
    return row


def check(record, scheduled, scripted):
    original_check(record, scheduled, scripted)
    row = record["observation"]
    notes = row["presentation"]
    require(len(notes) == len(row["actions"]), "Lost decoder observation")
    for index, (note, action) in enumerate(zip(notes, row["actions"], strict=True)):
        offered = note["offered"]
        expected = ("pair" if row["task"] == "fix" else "cite") if (
            not index and (scripted or record["arm"] == "value")) else None
        require(offered == expected, "Unexpected eligibility or regression in the opening presentation")
        keys = {"offered", "model_bytes", "prompt_sha256", "grammar_sha256"}
        if "expanded" in note:
            op = note["expanded"]
            require(not scripted and offered and (op == "cite_value" or (op == "set_value" and offered == "pair"))
                    and action.get("op") == ("finish" if op == "cite_value" else "finish-change"),
                    "Unconfirmed local choice")
            keys.add("expanded")
        require(set(note) == keys and type(note["model_bytes"]) is int
                and 0 < note["model_bytes"] <= action["bytes"]
                and (note["model_bytes"] < action["bytes"]) == bool(offered)
                and all(re.fullmatch("[a-f0-9]{64}", note[k]) for k in ("prompt_sha256", "grammar_sha256")),
                "Malformed presentation trace")
        if not index:
            require((note["prompt_sha256"] != action["initial"]) == bool(offered),
                    "Opening bytes differ from the recorded presentation")


def summary(records):
    result = original_summary(records)  # Also compares the untouched controller prompts.
    for arm, totals in result.items():
        notes = [note for record in records if record["arm"] == arm for note in record["observation"]["presentation"]]
        totals["controller_prompt_bytes"] = totals.pop("all_prompt_bytes")
        totals["presented_bytes"] = sum(note["model_bytes"] for note in notes)
        totals["offers"] = sum(note["offered"] is not None for note in notes)
        totals["expanded"] = Counter(note["expanded"] for note in notes if "expanded" in note)
    return result


driver.config, driver.check, driver.summary = config, check, summary
driver.project.trial = trial

if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2])
    else:
        driver.main()

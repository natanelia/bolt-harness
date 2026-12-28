#!/usr/bin/env python3
"""Compare the ordinary guided peer with one current-line vocabulary under identical controller prompts."""
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE.parent), str(ROOT / "scripts"), str(ROOT / "integrations/local")]
import adapter
from bench_release_decodes import driver
import peer

lab, require = driver.lab, driver.require
PROTOCOL = "741b3b793faf8c6b51b14cc74cf876252b2696fb959bb27bf0f6e877df97c20a"
require(lab.sha(driver.HERE) == PROTOCOL, "Unexpected release trial")
driver.HERE = HERE
driver.ARMS = ("usual", "line")
driver.ORDER = tuple((n, t, "line" if arm == "inspect_again" else arm) for n, t, arm in driver.ORDER)
original_config = driver.config
original_trial = driver.project.trial
original_check = driver.check
original_summary = driver.summary
TRACE = Path("line-presentation.jsonl")


def config(scripted):
    return dict(original_config(scripted), schema="bolt.line-tools/1", parent=PROTOCOL, order=driver.ORDER,
                adapter=lab.sha(HERE.with_name("adapter.py")),
                presentation="probe eligibility" if scripted else "guided vs current line")


def note(prompt, grammar):
    stamp = dict(size=len(prompt.encode()), prompt=adapter.text_digest(prompt),
                 schema=adapter.text_digest(adapter.compact(grammar)))
    with TRACE.open("ab") as out:
        out.write(driver.wire(stamp))


def serve(arm):
    require(arm in (*driver.ARMS, "scripted"), "Wrong peer")
    if arm == "scripted":
        # Both controls run the original scripted decisions. Record the
        # alternate view of the SAME requests. Never put a label into it.
        serve_peer = peer.serve

        def service(folder, memory, model, decide, key):
            def probe(request, checkpoint):
                raw = request["prompt"]
                schema = peer.guide_actions(raw, peer.operation_first(request["response_schema"]))
                view = adapter.present(peer, raw, schema)
                if view:
                    note(view.prompt, adapter.grammar(view.writable))
                else:
                    note(raw, schema)
                return decide(request, checkpoint)
            return serve_peer(folder, memory, model, probe, key)

        peer.serve = service
    else:
        original = peer.checked_runtime

        def recorder(binding):
            class Measured(original(binding)):
                def create_chat_completion(self, **kwargs):
                    message, = kwargs["messages"]
                    note(message["content"], kwargs["response_format"]["schema"])
                    return super().create_chat_completion(**kwargs)
            return Measured

        peer.checked_runtime = recorder
        if arm == "line":
            adapter.install(peer)
    driver.trial.serve("scripted" if arm == "scripted" else "choices")


def trial(binary, home, *args):
    row = original_trial(binary, home, *args)
    raw = (home.parent / TRACE).read_bytes()
    require(0 < len(raw) <= 4096, "Invalid presentation trace")
    row["presentation"] = list(map(json.loads, raw.splitlines()))
    return row


def check(record, scheduled, scripted):
    original_check(record, scheduled, scripted)
    row = record["observation"]
    for index, (note, action) in enumerate(zip(row["presentation"], row["actions"], strict=True)):
        shorter = (scripted or record["arm"] == "line") and index == 0
        require(set(note) == {"size", "prompt", "schema"} and type(note["size"]) is int
                and 0 < note["size"] <= action["bytes"] and (note["size"] < action["bytes"]) == shorter
                and all(re.fullmatch(r"[a-f0-9]{64}", note[k]) for k in ("prompt", "schema")),
                "Missing or altered model input")
        if not index:
            require((note["prompt"] != action["initial"]) == shorter, "Different opening prompt")
            if shorter:
                expected = adapter.grammar(row["task"] == "fix")
                require(note["schema"] == adapter.text_digest(adapter.compact(expected)), "Wrong line grammar")


def summary(records):
    result = original_summary(records)
    for arm, totals in result.items():
        rows = [r["observation"] for r in records if r["arm"] == arm]
        totals["controller_bytes"] = totals.pop("all_prompt_bytes")
        totals["model_bytes"] = sum(n["size"] for r in rows for n in r["presentation"])
        totals["first_decision_deliveries"] = sum(r["grade"]["delivered"] and len(r["actions"]) == 1 for r in rows)
    return result


def compare_probe(rows, controls):
    initial = {(r["observation"]["case"], r["observation"]["task"]): r["observation"]["presentation"][0]
               for r in controls}
    for record in rows:
        if record["arm"] == "line":
            row = record["observation"]
            require(row["presentation"][0] == initial[(row["case"], row["task"])], "Input differs from preflight")


driver.config, driver.check, driver.summary = config, check, summary
driver.project.trial = trial

if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2])
    elif sys.argv[1:2] == ["--compare"]:
        require(len(sys.argv) == 4, "Use --compare NATIVE.jsonl SCRIPTED.jsonl")
        rows = driver.audit(Path(sys.argv[2]), False)
        compare_probe(rows, driver.audit(Path(sys.argv[3]), True))
        print(json.dumps(summary(rows), sort_keys=True))
    else:
        driver.main()

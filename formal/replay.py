"""Project synthetic Gate A events to the finite vocabulary of BoltRepair.

Check the input vocabulary, bytes, event order and IDs here. Let TLA+ decide
whether the resulting actions and terminal outcome are consistent with its
transition relation. Never interpolate arbitrary inputs into a TLA+ module.
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ci_check as ci
from report import manifest, patch_bytes, require, validate_spans

CASES = ("python-agent", "python-recipe", "python-external", "clear-all", "both-removed",
         "javascript-recipe", "typescript-external", "recheck-export", "memory", "timeout",
         "cancelled", "changed-during-run", "changed-test", "changed-patch")
PATCHES = {"correct.patch": "correct", "agent.patch": "correct", "clear-all.patch": "clearAll",
           "both-removed.patch": "bothRemoved"}
FIXED = {"changed-test": "editedTests", "changed-patch": "changedDiff"}
WORK = {"agent": "model_decision", "recipe": "recipe", "external": "external_diff"}


def read(path):
    require(path.stat().st_size <= ci.MAX_STREAM, "Unexpectedly large recording")
    return path.read_bytes()


def bind_change(receipt):
    # Identify the algorithm by the independently reconstructed postimage.
    language = receipt["environment"]["language"]
    require(language in ci.FILES, "Unsupported fixture")
    folder = ROOT / "examples" / language
    name = ci.FILES[language]
    source = (folder / name).read_bytes()
    mode = receipt["base"]["mode"]
    require(receipt["base"] == manifest(name, mode, source), "Wrong working bytes")
    if receipt["candidate"] is None:
        return None
    for filename, rule in PATCHES.items():
        path = folder / filename
        if path.is_file():
            post = patch_bytes(source, path.read_bytes().decode("utf-8"), name)
            if receipt["candidate"] == manifest(name, mode, post):
                return rule
    raise ValueError("The postimage is outside the finite model.")


def expected_digest(change):
    # Separate, finite reference including the two nonconforming changes.
    table = {"correct": {0}, "bothRemoved": {0, 2}, "clearAll": set()}
    rows = []
    for i, (graph, removed) in enumerate(ci.cases()):
        edges = [list(edge) for edge in graph.split()]
        output = [edge for edge in edges if sum(v in removed for v in edge) in table[change]]
        rows.append(dict(id=i, output=output, previous=edges))
    return ci.digest(b"bolt.observations/1", json.dumps(rows, separators=(",", ":")).encode("ascii"))


def project_one(name, events, exported):
    plan, end = events[0], events[-1]
    r = end["receipt"]
    require(plan["event"] == "plan" and ci.hex_id(r["task"], 32)
            and all(e["task"] == r["task"] for e in events), "Unbound task")
    require(plan["route"] == r["route"] and r["route"] in WORK and plan["base"] == r["base"]
            and plan["guest"] == r["environment"]["runner"] and plan["scope"] == "stale-link/1"
            and plan["limits"] == r["limits"] and not r["host_changes"] and not plan["host_publication"],
            "Plan changed")
    require(end["status"] == r["status"] and end["exit"] == r["exit"] == ci.CODES[r["status"]],
            "Inconsistent recorded result")
    steps = []
    effects = set()
    change = bind_change(r)
    spans = r["trace"]["spans"]
    validate_spans(spans, r["elapsed_us"])
    i = 1
    for span in spans:
        op = span["operation"]
        if op != "setup":
            start = events[i]
            require(start["event"] == "start" and start["revision"] == span["revision"]
                    and start["operation"] == op, "Start/finish mismatch")
            i += 1
        if op in ("baseline", "candidate"):
            creation = events[i]
            require(creation["event"] == "guest_created" and creation["phase"] == op
                    and ci.hex_id(creation["effect"], 32) and creation["effect"] not in effects,
                    "Wrong or duplicate guest")
            effects.add(creation["effect"])
            steps.append("dispatchBase" if op == "baseline" else "dispatchCandidate")
            i += 1
        require(events[i]["event"] == "span" and ci.same(events[i]["span"], span), "Missing span")
        i += 1
        if op == "seal":
            require(change and span["outcome"] == "complete", "Unsealed change")
            steps.append(change)
        if op in ("baseline", "candidate"):
            entry = r["before" if op == "baseline" else "after"]
            if entry is None:
                if any(p["status"] == "cancelled" for p in r["reasons"]):
                    steps.append("cancelled")
                steps.append("lostAck" if r["unresolved_effects"] else ("noBaseline" if op == "baseline" else "missing"))
                continue
            obs = events[i]
            i += 1
            require(obs["event"] == "observation" and obs["phase"] == op == entry["phase"]
                    and obs["revision"] == entry["revision"] and obs["witness"] == entry["witness"]
                    and obs["inventory"] == entry["inventory"], "Wrong observation")
            if op == "baseline":
                reproduced = (entry["reproduced"] and entry["revision"] == r["base"]["revision"]
                              and entry["digest"] == ci.expected("baseline")["digest"])
                steps.append("reproduced" if reproduced else "wrongFailure")
            elif entry["revision"] != r["candidate"]["revision"]:
                steps.append("oldRevision")
            elif entry["inventory"] != 44 or entry["skips"] != 0:
                steps.append("changedInventory")
            elif span["metrics"]["truncated"]:
                steps.append("truncated")
            elif not entry["previous_unchanged"]:
                steps.append("mutatedInput")
            else:
                require(entry["digest"] == expected_digest(change), "Result differs from independent reference")
                steps.append("complete")
    require(i == len(events)-1, "Unexpected event")
    usage = r["usage"]
    require(usage["amount_microusd"] == usage["outstanding_microusd"] == usage["metered_calls"] == 0
            and usage["guest_attempts"] == len(effects)
            and usage["model_calls"] == sum(s["operation"] == "model_decision" for s in spans), "Dispatch drift")
    operations = [s["operation"] for s in spans]
    if change:
        require(operations.index("baseline") < operations.index(WORK[r["route"]]) < operations.index("seal"),
                "Change was not bound to a reproduced failure")
    if name in FIXED:
        require(r["route"] == "external" and operations == ["setup", "import"]
                and spans[-1]["outcome"] != "complete", "Missing pre-dispatch diff denial")
    else:
        for reason in r["reasons"]:
            if reason["status"] in {"stale", "cancelled", "exhausted"} and reason["status"] not in steps:
                steps.append(reason["status"])
    if not effects or (steps and steps[-1] in {"stale", "exhausted"} and not r["after"]):
        steps.append("stop")
    # The public protocol does not expose fsync. A terminal receipt implies
    # the two close transitions. Crash boundaries are checked separately.
    steps.extend(("sync", "deliver"))
    if exported or end["status"] == "verified":
        steps.append("export" if exported else "leave")
    return dict(case=name, route=FIXED.get(name, r["route"]), steps=steps, verdict=end["status"],
                guests=len(effects), calls=int(usage["model_calls"]), exported=exported)


def project(directory, work):
    recorded = []
    export_stream = read(directory/"export.events.jsonl")
    export = ci.decode(export_stream)[-1]
    require(export["status"] == "answered" and export["exit"] == 0
            and export["result"]["applied"] is False, "Missing inert export")
    for name in CASES:
        raw = read(directory/(name+".events.jsonl"))
        events = ci.decode(raw)
        require(ci.same(events[-1], json.loads(read(directory/(name+".json")))), "Terminal differs from stream")
        if name == "python-agent":
            r = events[-1]["receipt"]
            require(export["result"]["id"] == r["task"] and export["result"]["revision"] == r["candidate"]["revision"]
                    and json.loads(read(directory/"python-patch/receipt.json")) == r, "Export differs from selected run")
        record = project_one(name, events, name == "python-agent")
        record.update(sha256=hashlib.sha256(raw).hexdigest(), event_count=len(events))
        recorded.append(record)
    lines = ["---- MODULE Recorded ----"]
    refs = []
    for i, case in enumerate(recorded, 1):
        actions = ", ".join(json.dumps(action) for action in case["steps"])
        lines.append(f"Steps{i} == <<{actions}>>")
        refs.append((f'[route |-> "{case["route"]}", steps |-> Steps{i}, '
                     f'verdict |-> "{case["verdict"]}", guests |-> {case["guests"]}, calls |-> {case["calls"]}, '
                     f'exported |-> {str(case["exported"]).upper()}]'))
    lines += ["RecordedRuns == <<\n    "+",\n    ".join(refs)+"\n>>", "====", ""]
    (work/"Recorded.tla").write_text("\n".join(lines), encoding="utf-8")
    return dict(cases=recorded, export_sha256=hashlib.sha256(export_stream).hexdigest(),
                binary_sha256=json.loads(read(directory/"summary.json"))["binary_sha256"])



def class_set(mask):
    return "{" + ",".join(str(i) for i in range(4) if mask & (1 << i)) + "}"


def build_matrix(work, rows):
    entries = []
    for r in rows:
        require(r["language"] in ci.FILES and r["verdict"] in ("failed", "verified"), "Unsupported filter result")
        require(all(type(r[k]) is int and 0 <= r[k] <= 44 for k in ("mask", "prediction", "passed", "first", "skips")),
                "Invalid result numbers")
        entries.append(f'[language |-> "{r["language"]}", rule |-> {class_set(r["mask"])}, '
                       f'predicted |-> {class_set(r["prediction"])}, passed |-> {r["passed"]}, first |-> {r["first"]}, '
                       f'skips |-> {r["skips"]}, previous |-> {"TRUE" if r["previous"] is True else "FALSE"}, '
                       f'verdict |-> "{r["verdict"]}"]')
    source = "---- MODULE Measured ----\nRuns == {\n    " + ",\n    ".join(entries) + "\n}\n====\n"
    (work/"Measured.tla").write_text(source, encoding="utf-8")


def matrix(path, work):
    import predicate_lab as lab
    require(path.stat().st_size < 16*1024*1024, "Excessive matrix size")
    raw = path.read_bytes()
    lines = raw.splitlines()
    require(len(lines) == 50 and all(len(line) <= ci.MAX_STREAM for line in lines), "Wrong matrix length")
    meta, tail = json.loads(lines[0]), json.loads(lines[-1])
    require(meta["schema"] == "bolt.filter-lab/1" and meta["live"] is True and meta["binary_sha256"] == ci.EXECUTABLE
            and tail == {"completed": 48, "guest_attempts": 96}, "Missing guest results")
    rows = []
    tasks = set()
    for line, (lang, mask) in zip(lines[1:-1], lab.order()):
        entry = json.loads(line)
        require((lang, mask) == (entry["language"], entry["mask"]), "Trial order drift")
        lab.validate(entry, True)
        preview = entry["preview"]["result"]
        check = entry["check"]
        tasks.add(check["task"])
        obs = check["receipt"]["after"]
        predicted = sum(1 << i for i, r in enumerate(preview["rows"]) if r["predicted"] == "keep")
        rows.append(dict(language=lang, mask=mask, prediction=predicted, passed=obs["passed"],
                         first=(obs["first_failure"] or {"id": 44})["id"], skips=obs["skips"],
                         previous=obs["previous_unchanged"], verdict=check["status"]))
    require(len(tasks) == 48, "An attempt was reused")
    build_matrix(work, rows)
    return dict(sha256=hashlib.sha256(raw).hexdigest(), binary_sha256=meta["binary_sha256"], rows=rows)


def recovery(path, work):
    raw = read(path)
    data = json.loads(raw)
    require(data["schema"] == "bolt.guard-tests/1" and data["live_guest"] is True
            and data["binary_sha256"] == ci.EXECUTABLE, "Missing live recovery results")
    journal = data["results"]["journal"]
    require(journal["frames"] == ["started", "intent", "settled", "sealed", "intent", "settled",
                                  "prepared", "delivery"], "Unexpected journal history")
    attempts = journal["attempts"]
    require(len(attempts) == 26, "Unexpected number of recovery cases")
    entries = []
    for a in attempts:
        require(a["fault"] in ("prefix", "torn", "checksum", "duplicate", "inconsistent", "intact")
                and all(type(a[k]) is int and 0 <= a[k] <= 255 for k in ("frame", "review", "export", "identified")),
                "Unexpected recovery observation")
        entries.append(f'[fault |-> "{a["fault"]}", frame |-> {a["frame"]}, review |-> {a["review"]}, '
                       f'export |-> {a["export"]}, identified |-> {a["identified"]}]')
    source = "---- MODULE RecoveryRuns ----\nTrials == {\n    " + ",\n    ".join(entries) + "\n}\n====\n"
    (work/"RecoveryRuns.tla").write_text(source, encoding="utf-8")
    return dict(sha256=hashlib.sha256(raw).hexdigest(), binary_sha256=data["binary_sha256"], cases=attempts)

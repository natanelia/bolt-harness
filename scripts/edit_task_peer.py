"""One fixed local read and exact edit inside bench_edit_task's disposable namespace.

The endpoint accepts no external model, source, command, file path or tool arguments.
The outer process checks the actual returned artifact independently.
"""
import json
from pathlib import Path
import os
import re
import stat
import sys

if __name__ == "__main__":
    if __file__ != "/measure" or not Path("/timed").is_file():
        raise SystemExit("Use bench_edit_task.py.")
    # A read-only directory with exactly one mounted module. Python runs with -ISB.
    sys.path.insert(0, "/fixture")

import read_task_peer as read
from read_task_peer import CLOCK, LABEL, PROJECT, decode, encode, sha

PROMPT = ("Read /work/label.py and change only LABEL from Grey to Gray. "
          "Preserve every other byte. Report done.")
BEFORE = 'LABEL = "Grey"'
AFTER = 'LABEL = "Gray"'
NEIGHBOR = 'FALLBACK = "Grey"'
ANSWER = "done"
TOOLS = {
    "bolt": ["inspect", "change"],
    "codex": ["exec_command", "apply_patch via exec_command"],
    "pi": ["read", "edit"],
    "claude": ["Read", "Edit"],
}
# The scripted offline Codex model advertises exec_command. Its built-in patch
# handler recognizes this exact literal and emits a file_change item.
CODEX_EDIT = """apply_patch <<'PATCH'
*** Begin Patch
*** Update File: label.py
@@
-LABEL = "Grey"
+LABEL = "Gray"
*** End Patch
PATCH"""
MESSAGES = {
    "pi": "Successfully replaced 1 block(s) in /work/label.py.",
    "claude": ("The file /work/label.py has been updated successfully. "
               "(file state is current in your context — no need to Read it back)"),
}
LOG = {
    "codex": b"Reading additional input from stdin...",
    "claude": b'[claude-code:unrecognized_model] {"model":"offline-fixture","query_source":"sdk"}',
}
STATE = "/home/bench/state"
EXPORT = Path("/home/bench/export")
CHECKS = "/contract/counts.json"


def require(condition):
    if not condition:
        raise ValueError("Incomplete or unexpected offline edit")


def source(cycle):
    marker = "item_" + sha(f"bolt.edit-task/1:{cycle}")[:12]
    return f'PAGE = "{marker}"\n{NEIGHBOR}\n{BEFORE}\nCURRENCY = "USD"\nORDER = 42\n'


def contract():
    return encode(dict(kind="text", cases=[
        dict(name=name, path=LABEL.name, literal=match, before=old, after=new)
        for name, match, old, new in (("old", BEFORE, 1, 0), ("new", AFTER, 0, 1), ("preserve", NEIGHBOR, 1, 1))
    ]))


def arguments(exchange):
    """Use the read benchmark's temporary native profiles and local servers."""
    arm = exchange.arm
    options = read.arguments(exchange)
    if arm == "bolt":
        profile = options[options.index("--local-profile") + 1]
        return ["--json", "--state", STATE, "fix", PROMPT, "--base", str(PROJECT), "--file", LABEL.name,
                "--contract", CHECKS, "--provider", "local", "--local-profile", profile,
                "--max-decisions", "2", "--max-edits", "1"]

    def select(flag, old, value):
        i = options.index(flag) + 1
        require(options[i] == old)
        options[i] = value

    require(options[-1] == read.PROMPT)
    options[-1] = PROMPT
    if arm == "pi":
        select("--tools", "read", "read,edit")
    elif arm == "claude":
        select("--tools", "Read", "Read,Edit")
        select("--allowedTools", "Read", "Read,Edit")
        select("--max-turns", "2", "3")
    else:
        require(arm == "codex")
        select("--sandbox", "read-only", "workspace-write")
    return options


def edit_arguments(arm):
    if arm == "pi":
        return dict(path=str(LABEL), edits=[dict(oldText=BEFORE, newText=AFTER)])
    if arm == "claude":
        return dict(file_path=str(LABEL), old_string=BEFORE, new_string=AFTER, replace_all=False)
    require(arm == "codex")
    return dict(cmd=CODEX_EDIT)


def stream(arm, turn):
    """Explicit, distinct IDs for the read, the one edit, and the terminal answer."""
    answer = ANSWER if turn == 2 else None
    if arm == "codex":
        events = read.responses(answer)
        if turn == 1:
            created, start, delta, done, end = events
            created["response"]["id"] = end["response"]["id"] = "resp_edit"
            start["item"].update(id="fc_edit", call_id="call_edit")
            delta.update(item_id="fc_edit", delta=encode(edit_arguments(arm)).decode())
            done["item"] = dict(start["item"], arguments=delta["delta"], status="completed")
            end["response"]["output"] = [done["item"]]
    else:
        events = read.messages(arm, answer)
        if turn:
            events[0]["message"]["id"] = "msg_edit" if turn == 1 else "msg_done"
        if turn == 1:
            events[1]["content_block"].update(name=TOOLS[arm][1], id="toolu_edit")
            events[2]["delta"]["partial_json"] = encode(edit_arguments(arm)).decode()
    return b"".join(b"event: " + event["type"].encode() + b"\ndata: " + encode(event) + b"\n\n"
                    for event in events)


def acknowledgement(arm, body, text):
    """Require the exact second tool call, arguments, success and retained first read."""
    if arm == "codex":
        *history, call, result = body["input"]
        require(read.extract(arm, {"input": history}) == text and call["type"] == "function_call"
                and call["name"] == "exec_command" and decode(call["arguments"]) == edit_arguments(arm)
                and result["type"] == "function_call_output" and call["call_id"] == result["call_id"] == "call_edit")
        require(re.fullmatch(r"Wall time: [0-9]+\.[0-9]+ seconds\nOutput:\nExit code: 0\n"
                             r"Wall time: (?:0|[0-9]+\.[0-9]+) seconds\nOutput:\n"
                             r"Success\. Updated the following files:\nM label\.py\n", result["output"]))
    else:
        *history, call, result = body["messages"]
        require(read.extract(arm, {"messages": history}) == text and call["role"] == "assistant"
                and result["role"] == "user")
        use, = call["content"]
        reply, = result["content"]
        require(use["type"] == "tool_use" and use["name"] == TOOLS[arm][1]
                and json.dumps(use["input"], sort_keys=True) == json.dumps(edit_arguments(arm), sort_keys=True)
                and reply["type"] == "tool_result"
                and use["id"] == reply["tool_use_id"] == "toolu_edit" and reply.get("is_error", False) is False
                and reply["content"] == MESSAGES[arm])


class Exchange:
    def __init__(self, arm, cycle):
        self.arm = arm
        self.text = source(cycle)
        self.requests = []
        self.auxiliary = 0
        self.failed = False
        self.read_hash = None

    def reply(self, body, size):
        received = CLOCK()
        arm, turn = self.arm, len(self.requests)
        require(0 < size <= read.MAX_BODY and turn < (2 if arm == "bolt" else 3))
        if not turn:
            # The distinguishing first line must first arrive via the read tool.
            require(self.text.split('"')[1].encode() not in encode(body))
        if arm == "bolt":
            state = decode(body["prompt"].strip().splitlines()[-1])
            require(state["goal"] == PROMPT and state["mode"] == "fix" and state["base"] == "r0")
            if not turn:
                require(state["recent"] == [])
                action = dict(op="inspect", path=LABEL.name, start=1, end=0, query="")
            else:
                entry, = state["recent"]
                item = entry["result"]
                require(entry["op"] == "inspect" and entry["base"] == item["base"] == "r0"
                        and item["path"] == LABEL.name and item["span"] == "s1" and item["editable"] is True
                        and item["more"] is False and item["new_file"] is False and item["text"] == self.text
                        and type(item["start"]) is type(item["end"]) is int
                        and (item["start"], item["end"]) == (1, self.text.count("\n")))
                self.read_hash = sha(item["text"])
                action = dict(op="change", base="r0", edits=[dict(span="s1", old=BEFORE, new=AFTER)])
            payload = dict(action=action, input_tokens=0, output_tokens=0)
        else:
            require(body["model"] == read.MODEL and body["stream"] is True)
            if not turn:
                prompt = body["input" if arm == "codex" else "messages"][-1]
                require(prompt["role"] == "user" and any(part.get("text") == PROMPT for part in prompt["content"]))
                names = {item.get("name") for item in body["tools"]}
                expected = {"exec_command"} if arm == "codex" else set(TOOLS[arm])
                require(expected <= names)
            elif turn == 1:
                text = read.extract(arm, body)
                require(text == self.text)
                self.read_hash = sha(text)
            else:
                acknowledgement(arm, body, self.text)
            payload = stream(arm, turn)
        self.requests.append((received, CLOCK(), size))
        return payload


def bytestream(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 4096)
    with path.open("rb") as handle:
        raw = handle.read(4097)
    require(len(raw) == info.st_size)
    return raw.decode("utf-8")


def snapshot():
    require(list(PROJECT.iterdir()) == [LABEL] and stat.S_IMODE(LABEL.lstat().st_mode) == 0o600)
    return bytestream(LABEL)


def records(output):
    lines = output.splitlines(keepends=True)
    require(lines and all(line.endswith(b"\n") for line in lines))
    return [decode(line) for line in lines], lines


def bolt_events(rows, status):
    task = rows[0]["task"]
    require(re.fullmatch("[0-9a-f]{32}", task) and all(
        row["schema"] == "bolt.event/1" and row["task"] == task and type(row["seq"]) is int
        and row["seq"] == i and (row["event"] == "terminal") == (i == len(rows))
        for i, row in enumerate(rows, 1)))
    require(rows[-1]["status"] == status and type(rows[-1]["exit"]) is int and rows[-1]["exit"] == 0)
    return task


def bolt_receipt(output, text):
    rows, lines = records(output)
    task = bolt_events(rows, "verified")
    receipt = rows[-1]["receipt"]
    require(receipt["schema"] == "bolt.receipt/1" and receipt["task"] == task and receipt["status"] == "verified"
            and type(receipt["exit"]) is int and receipt["exit"] == 0 and receipt["host_changes"] is False
            and receipt["unresolved_effects"] == [] and receipt["provider"] == "local"
            and receipt["local"]["fixture"] is True and receipt["scope"] == [
                dict(path=LABEL.name, editable=True, create=False, bytes=len(text.encode()))])
    selected, = receipt["scope"]
    require(selected["editable"] is True and selected["create"] is False and type(selected["bytes"]) is int)
    usage = receipt["usage"]
    for key, count in dict(checks=2, decisions=2, edits=1, local_requests=2, chatgpt_requests=0,
                           api_key_calls=0, guest_attempts=0, codex_invocations=0, invalid_actions=0).items():
        require(type(usage[key]) is int and usage[key] == count)
    proof = {k: receipt[k] for k in ("base", "candidate", "contract", "checker", "patch_digest", "patch_bytes")}
    grades = [item["data"] for item in rows if item.get("operation") == "evidence"]
    require(len(grades) == 2)
    for i, name in enumerate(("before", "after")):
        grade = receipt[name]
        require(grade == grades[i] and grade["revision"] == proof[("base", "candidate")[i]]
                and grade["contract"] == proof["contract"] and grade["baseline"] is (i == 0)
                and all(type(grade[k]) is int for k in ("skips", "passed", "total"))
                and grade["skips"] == 0 and grade["passed"] == grade["total"] == 3 and grade["failures"] == [])
        proof[name] = grade["observed_digest"]
    (index, change), = [(i, row["data"]) for i, row in enumerate(rows) if row.get("operation") == "change"]
    require(change == dict(base="r1", revision=proof["candidate"], patch_bytes=proof["patch_bytes"]))
    return task, proof, sum(map(len, lines[:index + 1]))


def export(binary, task):
    """Reopen the private result after exit to obtain the exact patch and inverse."""
    cmd = [binary, "--json", "--state", STATE, "export", task, "--with-undo", "--out", str(EXPORT)]
    out, err, _, _, stats = read.collect(cmd)
    rows, _ = records(out)
    require(not err and bolt_events(rows, "answered") == task)
    result = rows[-1]["result"]
    require(result["verified"] is True and result["host_changes"] is False and (EXPORT / "COMPLETE").is_file())
    return bytestream(EXPORT / "change.patch"), bytestream(EXPORT / "undo.patch"), stats["wall_ns"]


def delivery(arm, output, text):
    if arm == "pi":
        require(output == b"done\n")
        return len(output), False
    rows, lines = records(output)
    if arm == "claude":
        row, = rows
        require(row["type"] == "result" and row["subtype"] == "success" and row["is_error"] is False
                and type(row["num_turns"]) is int and row["num_turns"] == 3 and row["result"] == ANSWER)
        return len(output), False
    require(arm == "codex" and rows[-1]["type"] == "turn.completed"
            and sum(row["type"] == "turn.completed" for row in rows) == 1
            and not any(item["type"] in ("error", "turn.failed") for item in rows))
    completed = [(i, item["item"]) for i, item in enumerate(rows) if item["type"] == "item.completed"]
    warnings = [item["message"] for _, item in completed if item["type"] == "error"]
    require(warnings in ([], [read.CODEX_METADATA_WARNING]))
    (_, inspected), (_, change), (index, answer) = [item for item in completed if item[1]["type"] != "error"]
    require(inspected["type"] == "command_execution" and inspected["status"] == "completed"
            and type(inspected["exit_code"]) is int and inspected["exit_code"] == 0
            and inspected["aggregated_output"] == text and change["type"] == "file_change"
            and change["status"] == "completed" and change["changes"] == [dict(path=str(LABEL), kind="update")]
            and answer["type"] == "agent_message" and answer["text"] == ANSWER)
    return sum(map(len, lines[:index + 1])), bool(warnings)


def run(arm, cycle, command):
    require(arm in TOOLS and 0 <= cycle <= 500 and not list(PROJECT.iterdir()) and Path.cwd() == PROJECT)
    require(Path(CHECKS).read_bytes() == contract() and os.statvfs(CHECKS).f_flag & os.ST_RDONLY)
    exchange = Exchange(arm, cycle)
    with LABEL.open("xb") as target:
        target.write(exchange.text.encode())
    before = snapshot()
    original = LABEL.stat()
    require(before == exchange.text)
    out, err, arrivals, start, stats = read.collect(command + arguments(exchange))
    after_exit = CLOCK()
    require(not exchange.failed and not exchange.auxiliary and len(exchange.requests) == (2 if arm == "bolt" else 3))
    require(not err or err.strip() == LOG.get(arm))

    def received(end):
        return next(t for offset, t in arrivals if end <= offset) - start

    (first, first_reply, _), (second, second_reply, _) = exchange.requests[:2]
    checkout = snapshot()
    if arm == "bolt":
        # The original selection remains unchanged even after publication of
        # the inert export. Remove the synthetic session secret before export.
        del os.environ["BOLT_LOCAL_SECRET"]
        task, proof, offset = bolt_receipt(out, before)
        ack = received(offset)
        result, fallback = received(len(out)), False
        patch, inverse, export_ns = export(command[0], task)
        require(checkout == before == snapshot() and LABEL.stat().st_ino == original.st_ino
                and LABEL.stat().st_ctime_ns == original.st_ctime_ns)
        artifact = dict(checkout=checkout, patch=patch, inverse=inverse, receipt=proof)
        final_reply = None
    else:
        ack = exchange.requests[2][0] - start
        final_reply = exchange.requests[2][1] - start
        offset, fallback = delivery(arm, out, before)
        result, export_ns = received(offset), None
        artifact = dict(checkout=checkout)
    # Independent byte grading happens in the outer driver after the sandbox
    # exits. Only fixed, synthetic artifacts leave this private workspace.
    require(checkout == (before if arm == "bolt" else before.replace(BEFORE, AFTER)))
    return dict(arm=arm, cycle=cycle, tools=TOOLS[arm], protocol=read.PROTOCOLS[arm],
                source_sha256=sha(before), read_sha256=exchange.read_hash, artifact=artifact,
                requests=len(exchange.requests), request_bytes=[n for _, _, n in exchange.requests],
                auxiliary=exchange.auxiliary, metadata_fallback=fallback, exit=0, errors=0,
                first_ns=first-start, first_reply_ns=first_reply-start,
                evidence_ns=second-start, edit_reply_ns=second_reply-start, edit_ack_ns=ack,
                final_reply_ns=final_reply, result_ns=result, wall_ns=stats["wall_ns"],
                reaped_ns=after_exit-start, export_ns=export_ns, artifact_ns=CLOCK()-start,
                cpu_us=stats["cpu_us"], maxrss_kib=stats["maxrss_kib"], stdout_bytes=len(out),
                stderr_bytes=len(err))


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps(run(sys.argv[1], int(sys.argv[2]), sys.argv[3:])))

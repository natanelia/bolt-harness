#!/usr/bin/env python3
"""Interrupt an offline add-on session after a grouped search and audit the saved cancellation."""
import argparse
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile
import threading

# Support python -ISB from the extracted package without importing from the working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_host import binary_id, check_profile, digest, package, require

WINDOWS = os.name == "nt"
SIGNAL = "CTRL_BREAK_EVENT" if WINDOWS else "SIGINT"
SOURCE = b'export const colour = "Grey";\r\n// keep\r\n'
ADVICE = "Check the two lines and preserve the spelling.\n"
QUERIES = ["Grey", "absent", "keep"]
CAP = 256 * 1024


def parse(raw):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "Duplicate event field")
        return obj
    return json.loads(raw, object_pairs_hook=unique)


def idle_services(usage):
    required = ("guest_attempts", "edits", "checks", "invalid_actions",
                "chatgpt_requests", "codex_invocations", "api_key_calls")
    # The controller omits these two counters when they are zero.
    optional = ("mcp_requests", "local_requests")
    return (all(type(usage[k]) is int and usage[k] == 0 for k in required)
            and all(k not in usage or type(usage[k]) is int and usage[k] == 0 for k in optional))


def interrupt(cmd, options, pins):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0
    with tempfile.TemporaryFile() as err, subprocess.Popen(
            cmd, **options, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=err, creationflags=flags) as child:
        # The Windows anonymous pipe cannot be passed to select(). Keep stdin
        # open until exit so an EOF cannot masquerade as a handled signal.
        watchdog = threading.Timer(15, child.kill)
        watchdog.start()
        rows = []

        def receive(event):
            raw = child.stdout.readline(CAP + 1)
            require(len(raw) <= CAP and raw.endswith(b"\n"), "Incomplete " + event)
            row = parse(raw)
            require(row["schema"] == "bolt.event/1" and row["seq"] == len(rows)+1
                    and row["event"] == event and (not rows or row["task"] == rows[0]["task"]),
                    "Unexpected frame while waiting for " + event)
            rows.append(row)
            return row

        try:
            plan = receive("plan")
            prompt = receive("decision_required")
            require(plan["addons"] == pins and prompt["skills"]["documents"][0]["body"] == ADVICE,
                    "Unexpected selection or skill advice")
            args = {"name": "source.find", "input": {"queries": QUERIES}}
            program = "return await tools.extension(" + json.dumps(args) + ");"
            action = dict(op="run", name="code", input=program)
            child.stdin.write(json.dumps(action).encode() + b"\n")
            child.stdin.flush()
            result = receive("observation")["result"]
            hits = result["value"]["results"]
            require(result["advisory"] is True and result["tool"] == "code" and result["calls"] == 4
                    and [r["query"] for r in hits] == QUERIES
                    and [r["matches"] for r in hits] == [1, 0, 1]
                    and all(not r["truncated"] and len(r["hits"]) == r["matches"] for r in hits)
                    and [(h["path"], h["line"], h["byte"]) for r in hits for h in r["hits"]] ==
                    [("names.ts", 1, SOURCE.index(b"Grey")), ("names.ts", 2, SOURCE.index(b"keep"))],
                    "Grouped search, selection or call accounting changed")
            pending = receive("decision_required")
            require(pending["turn"] == 2 and "skills" not in pending, "Missing second decision")
            require(child.poll() is None, "Child exited before interruption")
            child.send_signal(getattr(signal, SIGNAL))
            end = receive("terminal")
            require(child.wait(timeout=5) == end["exit"] == 130 and end["status"] == "cancelled"
                    and not child.stdout.read(1) and os.fstat(err.fileno()).st_size == 0, "Unexpected cancellation delivery")
            receipt = end["receipt"]
            usage = receipt["usage"]
            require(receipt["schema"] == "bolt.receipt/1" and receipt["task"] == plan["task"]
                    and receipt["base"] == plan["base"] and receipt["status"] == "cancelled"
                    and receipt["exit"] == 130 and receipt["provider"] == "session"
                    and receipt["addons"] == pins and ADVICE.strip() not in json.dumps(receipt)
                    and receipt["host_changes"] is False and receipt["unresolved_effects"] == []
                    and not receipt["answer"] and not receipt["references"] and not receipt["candidate"]
                    and type(usage["decisions"]) is int and usage["decisions"] == 1 and idle_services(usage),
                    "Cancellation accepted an answer, lost bindings or performed extra work")
            return receipt
        finally:
            watchdog.cancel()
            watchdog.join()
            if child.poll() is None:
                child.kill()


def exercise(binary, root, manifest):
    build, label, before = package(binary, manifest) if manifest else (None, None, binary_id(binary))
    project, state = root/"working tree", root/"state"
    project.mkdir()
    skill, pack = root/"SKILL.md", root/"source.json"
    doc = ("---\nname: review-colours\ndescription: Review colour names.\n---\n" + ADVICE).encode()
    tool = dict(name="find", description="Search selected files.", program="return await tools.search(input);")
    raw = json.dumps(dict(schema="bolt.extension/1", name="source", tools=[tool])).encode()
    files = {skill: doc, pack: raw, project/"names.ts": SOURCE, project/"private.ts": b"// absent\n"}
    for path, body in files.items():
        path.write_bytes(body)
    pins = dict(code_mode=True,
                skills=[dict(name="review-colours", bytes=len(doc), id=digest("bolt.skill/1", doc))],
                extensions=[dict(name="source", bytes=len(raw), id=digest("bolt.extension/1", raw))])
    env = dict(HOME=str(root), TMPDIR=str(root), TMP=str(root), TEMP=str(root), PATH="", NO_COLOR="1")
    if WINDOWS:
        env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(root))
    options = dict(cwd=project, env=env)
    command = [binary, "--bare", "--json", "--state", state]

    def read(code, *args):
        done = subprocess.run([*command, *args], **options, input=b"", capture_output=True, timeout=15)
        require(done.returncode == code and not done.stderr and 0 < len(done.stdout) <= CAP,
                "Unexpected " + args[0] + " result")
        events = list(map(parse, done.stdout.splitlines()))
        require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == i
                               and (e["event"] == "terminal") == (i == len(events))
                               for i, e in enumerate(events, 1)) and events[-1]["exit"] == code,
                "Incomplete " + args[0] + " evidence")
        return events[-1]

    doctor = read(0, "doctor")["result"]
    require(doctor["inference"] is False and doctor["host_apply"] is False, "Unexpected host profile")
    if build:
        check_profile(doctor, build, label)
    cmd = [*command, "ask", "Locate the colour", "--provider", "session", "--read", "names.ts",
           "--skill", skill, "--extension", pack, "--code-mode", "--max-decisions", "2"]
    receipt = interrupt(cmd, options, pins)
    require(not build or receipt["checker"] == build["checker"], "Checker differs from BUILD.json")
    task = receipt["task"]
    journal, = state.glob("*.nymcode")
    saved = binary_id(journal)
    review = read(130, "review", task)
    recovery = read(0, "recover", task)["result"]
    require(journal.stem == task and saved == binary_id(journal) and list(state.glob("*.nymcode")) == [journal]
            and review["status"] == "cancelled" and review["receipt"] == receipt
            and recovery["schema"] == "bolt.recovery/1" and recovery["task"] == task
            and recovery["recorded"] == "cancelled" and recovery["state"] == "complete"
            and not recovery["current"] and not recovery["more"] and not recovery["pending"]
            and not recovery["launcher"] and all(type(recovery[k]) is int and recovery[k] == 0
                    for k in ("grants_restored", "effects_replayed"))
            and [e["kind"] for e in recovery["events"]] == ["start", "prepared", "delivery"],
            "Recovery changed the receipt, lost cancellation or replayed authority")
    require(binary_id(binary) == before and all(p.read_bytes() == b for p, b in files.items())
            and set(project.iterdir()) == {project/"names.ts", project/"private.ts"}, "Fixture changed")
    return dict(schema="bolt.host-cancel/1", binary_sha256=before, driver_sha256=binary_id(Path(__file__)),
                manifest_checked=bool(build), host=platform.system(), machine=platform.machine(),
                os_release=platform.release(), bh_version=doctor["version"], bh_target=doctor["host"],
                signal=SIGNAL, status=receipt["status"], exit=receipt["exit"], completed_decisions=1,
                grouped_queries=len(QUERIES), calls=4, recorded=recovery["recorded"],
                effects_replayed=0, grants_restored=0, scope="offline session, responsive output")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--build", type=Path, help="Trusted BUILD.json from a verified package")
    parser.add_argument("--out", type=Path, help="Optional fresh JSON report path")
    args = parser.parse_args()
    try:
        require("NYMCODE_MANAGED_POLICY" not in os.environ, "This isolated fixture excludes managed sessions")
        with tempfile.TemporaryDirectory(prefix="bolt-cancel-") as name:
            data = exercise(args.binary.resolve(strict=True), Path(name).resolve(), args.build)
        text = json.dumps(data, sort_keys=True, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8", newline="\n") as out:
                out.write(text+"\n")
        print(text)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(f"Host cancellation check failed. {exc}")


if __name__ == "__main__":
    main()

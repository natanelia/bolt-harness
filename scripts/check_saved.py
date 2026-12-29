#!/usr/bin/env python3
"""Drive Trusted edits through save, restart, review, export and damage checks on Linux."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import tempfile
import time
import zlib

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_chat import PLAIN, receive, terminal
from check_chat_export import QUESTION, type_code
from check_chat_goal import BODY, CHANGE, SOURCE, SUITE
from compare import require, terminal as events, tree

AFTER = BODY.replace(b"Grey", b"Gray")
PROTECTED = 640
TEST = """import test from 'node:test';
import assert from 'node:assert/strict';
import { color, keep } from './label.ts';
test('label', () => assert.equal(color, 'Gray'));
test('keep', () => assert.equal(keep, 42));
"""


def fixture(model):
    sys.path.insert(0, str(HERE.parents[1] / "integrations/local"))
    import peer

    def decide(request, checkpoint):
        ctx = peer.strict_object(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
        previous = ctx["recent"]
        if ctx["goal"].startswith("Pair "):
            kind = ctx["goal"].split()[1]
            # Negative controls intentionally propose a pair when it was
            # not offered, or give a malformed pair. No repair call is allowed.
            choices = request["response_schema"]["properties"]["action"]["anyOf"]
            paired = [a for a in choices if "finish" in a["properties"]]
            require(len(paired) == int(kind != "minimal"), "Unstable project schema")
            offered = "finish on success" in ctx.get("response", "")
            require(offered == (kind not in ("read", "minimal", "wide", "contract")),
                    f"Unexpected finish option for {kind}")
            exact = dict(span="s1",old="Grey",new="Gray")
            action = dict(op="change", base=ctx["base"], edits=[exact], finish="Changed the label.")
            if kind == "bad-base":
                action["base"] = "r9"
            if kind == "bad-span":
                exact["span"] = "s7"
            if kind == "bad-old":
                exact["old"] = "missing"
            if kind == "more":
                action["edits"].append(dict(span="s1",old="color",new="colour"))
            if kind == "blank":
                action["finish"] = " "
            if kind == "omitted":
                del action["finish"]
            if kind == "replace":
                action["edits"] = [dict(span="s1",replace="new")]
        elif not previous:
            action = dict(op="inspect", path=SOURCE, start=1, end=1, query="")
        elif previous[-1]["op"] == "inspect":
            action = dict(op="change", base=ctx["base"], edits=[
                dict(span=previous[-1]["result"]["span"], old="Grey", new="Gray")])
        else:
            require(previous[-1]["op"] == "change", "Unexpected request")
            action = dict(op="finish", answer="Changed the label.", refs=[])
        with (model/"actions").open("a") as log:
            print(action["op"], file=log)
        return dict(action=action, input_tokens=0, output_tokens=0)

    peer.decide_fixture = decide
    sys.argv[1:] = [str(model), "--memory-mib", "128", "--fixture"]
    peer.main()


def outcome(proc, fd, timeout):
    # The slave PTY remains open for termios checks. Notice an early child
    # exit even when no more bytes arrive, including required recovery.
    deadline = time.monotonic()+timeout
    response = bytearray()
    while PLAIN not in response:
        remaining = deadline-time.monotonic()
        if remaining <= 0 or len(response) > 512*1024:
            raise TimeoutError(response[-640:])
        if select.select([fd], [], [], min(remaining, 0.25))[0]:
            response.extend(os.read(fd, 8192))
        elif proc.poll() is not None:
            raise RuntimeError(response[-640:])
    return bytes(response)


def exercise(binary, home, secret, checked, wide=False, paired=False):
    project = home/"project"
    source = project/SOURCE
    source.parent.mkdir(parents=True)
    source.write_bytes(BODY)
    if checked:
        (project/SUITE).write_text(TEST)
    if wide:
        (project/"generated").mkdir()
        for i in range(PROTECTED):
            (project/"generated"/f"row_{i:04}.ts").write_text(f"export const n = {i}\n")
    model = home.parent/"model"
    state = home/"tasks"
    options = ["chat", "--print", "--state", state, "--provider", "local",
               "--local-profile", model/"profile.json"]
    if paired:
        options.extend(["--max-decisions", "1", "--help-level", "guided"])
    with terminal(binary, home, options, NYMCODE_LOCAL_SECRET=secret) as (child, fd, _):
        receive(fd, PLAIN)
        goal = b"Pair ok "+CHANGE+b" @src/label.ts:1" if paired else CHANGE
        os.write(fd, goal+b"\r")
        receive(fd, b"then Enter")
        type_code(child, fd, b"y")
        response = outcome(child, fd, 160 if checked else 20)
        require(source.read_bytes() == AFTER and b"Saved to project" in response,
                f"Missing project edit {response[-700:]!r}")
        os.write(fd, b"/exit\r")
    prior_calls = (model/"actions").read_text()
    (journal,) = state.glob("*.nymcode")
    task = journal.stem
    before_dir = state/(task+"-original")
    intent, done = [state/(task+suffix) for suffix in (".install", ".installed")]
    # The complete write protocol lives in the same hash-chained BH3
    # journal. Read the framing and use only intact prefixes in restart tests.
    data = journal.read_bytes()
    offset, frames = 0, []
    while offset < len(data):
        length = int.from_bytes(data[offset+8:offset+12], "little")
        end = offset + 48 + length
        require(data[offset:offset+4] == b"BH3\0" and end <= len(data), "Damaged journal")
        frames.append((offset, json.loads(data[offset+44:end-4])))
        offset = end
    plan, finish = frames[-2:]
    require((before_dir/"0.before").read_bytes() == BODY and
            json.loads((before_dir/"paths.json").read_bytes()) == [SOURCE] and
            not intent.exists() and not done.exists() and
            [v["event"] for _, v in frames[-3:]] == ["delivery", "installing", "installed"]
            and len(plan[1]["originals"]) == len(finish[1]["identity"]) == 64, "Invalid recovery records")
    expected = tree(project)

    def run(*args, code=0):
        proc = subprocess.run([binary, "--state", state, "--json", *args], cwd=project,
                              env=dict(HOME=str(home), PATH=""), capture_output=True, timeout=30)
        rows = events(proc.stdout) if args[0] != "gc" else [json.loads(proc.stdout)]
        require(rows[-1]["event"] == "terminal", "Incomplete event stream")
        require(not proc.stderr and proc.returncode == rows[-1]["exit"] == code,
                (args[0], proc.returncode, proc.stdout[-380:], proc.stderr[-180:]))
        require(max(map(len, proc.stdout.splitlines())) <= 95*1024, "Oversized wire event")
        return rows

    normal = 0 if checked else 5
    # Synthesize a stop observed *after* the last swap but before its
    # settlement. Preserve the prior chain, and recompute the frame CRC.
    def sample(**changes):
        record = dict(finish[1], timing=dict(finish[1]["timing"], **changes))
        body = json.dumps(record, separators=(",", ":")).encode()
        header = bytearray(data[finish[0]:finish[0]+44])
        header[8:12] = len(body).to_bytes(4, "little")
        frame = header+body
        journal.write_bytes(data[:finish[0]]+frame+zlib.crc32(frame).to_bytes(4, "little"))

    for stop, code in [("cancelled", 130), ("exhausted", 3)]:
        sample(stop=stop)
        late = run("review", task, code=code)[-1]["receipt"]
        require(late["status"] == stop and late["host_changes"] is True and
                not late["unresolved_effects"], "A late stop hid the save or retained verification")
        recovery = run("recover", task)[-1]["result"]
        require(recovery["recorded"] == stop and recovery["pending"] is None,
                "Late stop did not survive replay")
    for change in [dict(stop="verified"), dict(finish_us=0), dict(elapsed_us=0)]:
        sample(**change)
        require("receipt" not in run("review", task, code=6)[-1],
                "Malformed settlement received a delivery")
    journal.write_bytes(data)
    rows = run("review", task, code=normal)
    receipt = rows[-1]["receipt"]
    impact, = [r["data"] for r in rows if r.get("operation") == "impact"]
    require(receipt["status"] == ("verified" if checked else "partial") and
            receipt["host_changes"] is True and not receipt["unresolved_effects"]
            and receipt["usage"]["checks"] == (2 if checked else 0)
            and receipt["review"] == "pending" and impact["host_changes"] is True
            and [p["path"] for p in impact["changed"]] == [SOURCE], "Wrong review or impact")
    if wide:
        pages = [p for p in rows if p["event"] == "impact_page"]
        paths = []
        for p in pages:
            require(p["task"] == task and p["candidate"] == receipt["candidate"] and
                    p["base"] == receipt["base"] and p["group"] == "protected"
                    and p["offset"] == len(paths) and p["count"] == PROTECTED and
                    1 <= len(p["paths"]) <= 64, "Incorrect impact page")
            paths.extend(item["path"] for item in p["paths"])
        require(impact["protected"] is None and
                impact["protected_pages"] == dict(pages=len(pages), count=PROTECTED)
                and paths == [f"generated/row_{i:04}.ts" for i in range(PROTECTED)],
                "Missing protected paths")
    run("apply", task, "--preview", code=2)
    folder = home/"export"
    # A restarted terminal must show the live saved patch before recording
    # feedback. A contrary save while the confirmation is visible cancels it.
    with terminal(binary, home, options, NYMCODE_LOCAL_SECRET=secret) as (child, fd, _):
        receive(fd, PLAIN)
        os.write(fd, b"/review "+task.encode()+b"\r")
        preview = receive(fd, PLAIN, 12)
        require(all(s in preview for s in (b"saved to project", b"Grey", b"Gray")), preview[-440:])

        def challenge(command):
            os.write(fd, command+b"\r")
            body = receive(fd, QUESTION, 12)
            code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", body)
            require(b"Grey" in body and b"Gray" in body and b"saved to project" in body,
                    "Missing review or location")
            return code

        note = state/(task+".review")
        token = challenge(b"/revise")
        source.write_bytes(AFTER+b"// changed during approval\n")
        type_code(child, fd, token)
        text = receive(fd, PLAIN)
        require(not note.exists() and b"Stale evidence" in text, text[-440:])
        source.write_bytes(AFTER)
        type_code(child, fd, challenge(b"/accept"))
        text = receive(fd, PLAIN)
        require(note.exists() and b"Recorded accept" in text, text[-440:])
        if checked:
            type_code(child, fd, challenge(b"/export "+os.fsencode(folder)))
            text = receive(fd, PLAIN)
            require(b"Exported verified patch and inverse" in text, text[-440:])
        os.write(fd, b"/exit\r")
    explained = run("explain", task, code=normal)
    final = explained[-1]["receipt"]
    if paired:
        require(final["usage"]["decisions"] == final["usage"]["edits"] == 1
                and final["status"] == "partial" and final["usage"]["checks"] == 0
                and final["answer"] == "Changed the label."
                and any(r.get("operation") == "timing" and r["data"]["operation"] == "finish_change"
                        for r in explained), "Combined decision lost its explicit finish or overclaimed")
    save, = [r["data"] for r in explained if r.get("operation") == "timing"
             and r["data"]["operation"] == "project_save"]
    timing = finish[1]["timing"]
    require(save["revision"] == receipt["candidate"]
            and 0 < save["start_us"] == timing["start_us"] < save["finish_us"] == timing["finish_us"]
            <= final["elapsed_us"] == timing["elapsed_us"]
            and save["controller_cpu_us"] == timing["cpu_us"] and timing["stop"] is None,
            "Installation was omitted from receipt timing")
    require(final["status"] == receipt["status"] and final["review"]["action"] == "accept",
            "Approval changed the automatic verdict")
    if checked:
        require(json.loads((folder/"undo.json").read_text())["matches_checkout"] is True,
                "Wrong inverse precondition")
        run("undo", task, "--out", home/"inverse")
        require((folder/"undo.patch").read_bytes() == (home/"inverse/undo.patch").read_bytes(),
                "Inverse disagrees with round trip")
    else:
        run("export", task, "--out", folder, code=2)
        run("export", task, "--out", folder, "--unverified")
    proof = json.loads((folder/"receipt.json").read_text())
    seal = (folder/"COMPLETE").read_text()
    result = run("verify-export", task, "--dir", folder, "--expected-seal", seal)[-1]["result"]
    require(proof["host_changes"] and proof["status"] == receipt["status"]
            and result["matches_checkout"] == "candidate" and result["matches_receipt"]
            and not result["verified"] and result["checks_run"] == 0, "Export validation drift")
    require(tree(project) == expected and prior_calls == (model/"actions").read_text(),
            "Review contacted the model or changed a file")
    if wide:
        neighbor = project/"generated/row_0639.ts"
        original = neighbor.read_bytes()
        neighbor.write_bytes(original+b"\n")
        run("verify-export", task, "--dir", folder, code=5)
        neighbor.write_bytes(original)

    hold, = run("gc", "--task", task, "--forget")[-1]["result"]["tasks"]
    require(hold["hold"] == "project save and private originals" and hold["confirm"] is None,
            "Cleanup could silently strand backups")
    def recovery_hold():
        broken = run("review", task, code=6)[-1]["receipt"]
        require(broken["host_changes"] is None and broken["unresolved_effects"] == [task],
                "Incomplete effect considered resolved")
        recovery = run("recover", task, code=6)[-1]["result"]
        require(recovery["pending"]["operation"] == "install" and recovery["pending"]["effect"] == task,
                "Recovery did not report the unconfirmed project change")
        run("verify-export", task, "--dir", folder, code=6)
        hold, = run("gc", "--task", task, "--forget")[-1]["result"]["tasks"]
        require(hold["hold"] == "unresolved effect" and hold["action"] == "keep" and
                hold["confirm"] is None, "Unresolved task could be deleted")
    cases = [(journal, data[:finish[0]]), (journal, data[:finish[0]+1]),
             (journal, data[:-1]), (journal, data[:plan[0]]),
             (before_dir/"0.before", BODY.replace(b"Grey", b"Pink")),
             (before_dir/"0.before", None), (before_dir/"paths.json", b"[]")]
    for target, replacement in cases:
        saved = target.read_bytes()
        if replacement is None:
            target.unlink()
        else:
            target.write_bytes(replacement)
        recovery_hold()
        target.write_bytes(saved)
        target.chmod(0o600)
    hidden = state/"held-aside"
    before_dir.rename(hidden)
    recovery_hold()
    hidden.rename(before_dir)
    # Previous versions used detached intent and completion files. Also
    # refuse old sidecars that collide with the new journal controls.
    revision = plan[1]["revision"].encode()
    intent.write_bytes(revision)
    done.write_bytes(b"v2:"+revision+b":"+finish[1]["identity"].encode())
    intent.chmod(0o600)
    done.chmod(0o600)
    recovery_hold()
    journal.write_bytes(data[:plan[0]])
    legacy = run("review", task, code=normal)[-1]["receipt"]
    require(legacy["host_changes"] and legacy["candidate"] == receipt["candidate"],
            "Could not load previous installation records")
    for marker, replacement in [(intent, None), (done, None), (done, b"v2:broken"),
                                (intent, b"8"*64), (done, b"X"*134)]:
        saved = marker.read_bytes()
        if replacement is None:
            marker.unlink()
        else:
            marker.write_bytes(replacement)
        recovery_hold()
        marker.write_bytes(saved)
        marker.chmod(0o600)
    intent.unlink()
    done.unlink()
    recovery_hold()
    journal.write_bytes(data)
    run("verify-export", task, "--dir", folder)
    # A new identity with identical bytes must still expire the saved binding.
    sibling = project/"src/tmp"
    sibling.write_bytes(AFTER)
    sibling.chmod(source.stat().st_mode & 0o777)
    sibling.replace(source)
    run("verify-export", task, "--dir", folder, code=5)
    stale = run("review", task, code=5)
    require(not any(r.get("operation") == "impact" for r in stale) and
            any("identity" in p["reason"] for p in stale[-1]["receipt"]["reasons"]),
            "Replaced file received current impact")
    require(source.read_bytes() == AFTER and (before_dir/"0.before").read_bytes() == BODY,
            "Changed checkout or backup")
    return dict(status=receipt["status"], review="accept", protected=PROTECTED if wide else int(checked),
                seal="matched", interruptions=len(cases)+8, late_stops=2, malformed=3, changed_identity="rejected")


def reject_pair(binary, home, key, kind):
    project = home/"project"
    path = project/SOURCE
    path.parent.mkdir(parents=True)
    path.write_bytes(BODY)
    if kind == "contract":
        (project/SUITE).write_text(TEST)
    initial = tree(project)
    state = home/"tasks"
    actions = home.parent/"model/actions"
    count = len(actions.read_text().splitlines())
    opts = ["chat", "--print", "--state", state, "--provider", "local",
            "--local-profile", home.parent/"model/profile.json", "--max-decisions", "1",
            "--help-level", "minimal" if kind == "minimal" else "guided"]
    with terminal(binary, home, opts, NYMCODE_LOCAL_SECRET=key) as (child, fd, _):
        receive(fd, PLAIN)
        selector = ":1-2" if kind == "wide" else ":1"
        os.write(fd, f"Pair {kind} edit Grey to Gray @{SOURCE}{selector}\r".encode())
        receive(fd, b"then Enter")
        type_code(child, fd, b"r" if kind == "read" else b"y")
        response = outcome(child, fd, 20)
        require(tree(project) == initial and b"Saved to project" not in response
                and not list(state.glob("*-original")), f"Invalid pair wrote user files: {kind}")
        os.write(fd, b"\x15/exit\r")
    require(len(actions.read_text().splitlines()) == count+1, f"Unexpected provider dispatch: {kind}")
    journal, = state.glob("*.nymcode")
    process = subprocess.run([binary,"--json","--state",state,"explain",journal.stem],cwd=project,
                             env=dict(HOME=str(home),PATH=""),capture_output=True,timeout=12)
    terminal_event = json.loads(process.stdout.splitlines()[-1])
    r = terminal_event["receipt"]
    require(r["status"] not in ("answered","verified") and r["host_changes"] is False
            and r["usage"]["edits"] == int(kind=="omitted")
            and r["usage"]["checks"] == r["usage"]["guest_attempts"] == 0,
            f"Unexpected accepted effect: {kind}, {r['status']}")


def run(binary, checked):
    with tempfile.TemporaryDirectory(prefix="saved-") as tmp:
        root = Path(tmp)
        secret = secrets.token_hex(32)
        with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", root/"model"],
                              cwd=root, stdout=subprocess.PIPE,
                              env=dict(NYMCODE_LOCAL_SECRET=secret)) as peer:
            try:
                require(select.select([peer.stdout], [], [], 8)[0] and
                        peer.stdout.readline().strip() == os.fsencode(root/"model/profile.json"),
                        "Fixture unavailable")
                trials = [exercise(binary, root/"simple", secret, False),
                          exercise(binary, root/"wide", secret, False, True),
                          exercise(binary, root/"pair", secret, False, paired=True)]
                denied = ("read", "minimal", "wide", "contract", "bad-base", "bad-span",
                          "bad-old", "more", "blank", "replace", "omitted")
                for kind in denied:
                    reject_pair(binary, root/("reject-"+kind), secret, kind)
                trials[-1].update(combined=1, denied=len(denied))
                if checked:
                    trials.append(exercise(binary, root/"checked", secret, True))
                return trials
            finally:
                peer.terminate()
                peer.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--guest", action="store_true")
        args = parser.parse_args()
        print(json.dumps(run(args.binary.resolve(strict=True), args.guest)))

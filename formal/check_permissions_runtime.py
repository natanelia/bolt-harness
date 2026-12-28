#!/usr/bin/env python3
"""Exercise the model's permission transitions through an actual Unix terminal.

The sole provider is a bundled, authenticated local fixture. The only commands
it can propose run the Python interpreter in a disposable sibling directory.
No user project, external service, real credential or model is required.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import secrets
import select
import subprocess
import sys
import tempfile
import termios
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_chat import receive
from check_chat_export import type_code
from check_statusline import Chat, START
from compare import require, sha, terminal as events

# An Euler circuit visits every ordered pair exactly once, including each
# permission being reselected without changing its name.
ROUTE = "rryrsrfyysyfssffr"
LABELS = {"r": "Read only", "y": "Trusted", "s": "Sandboxed", "f": "Full access"}
SOURCE = "sample.py"
BODY = b"color = 'Grey'\nkeep = 42\n"
FIELDS = "/statusline permissions requests input output cached"
READ = "Where is color defined?"
RUN = "Write a marker in the sibling."
HOLD = "Wait for a new selection before writing a marker."
SLOW = "Hold a file lock until stopped."
STALE = "Read color, write a marker, then try the earlier citation."
WRITE = """from pathlib import Path
import os
if 'BOLT_TEST_UNRELATED' in os.environ:
    raise SystemExit(1)
Path('marker').write_text('done')
"""
WAIT = """import fcntl, time
from pathlib import Path
with open('running', 'w') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    Path('started').touch()
    for _ in range(600):
        if not Path('started').exists():
            break
        time.sleep(.02)
    else:
        Path('unexpected').touch()
"""


def wait_for(path):
    until = time.monotonic() + 6
    while not path.exists():
        require(time.monotonic() < until, f"Missing signal {path.name}")
        time.sleep(.01)


def worker(directory):
    sys.path.insert(0, str(ROOT / "integrations/local"))
    import peer

    sibling = directory.parent / "sibling"
    parse = peer.strict_object

    def capture(frame):
        request = parse(frame)
        prompt = request["prompt"]
        _, suffix = prompt.removesuffix("\n").rsplit("\n", 1)
        # Retain a digest of the exact serialized request after excluding
        # only the per-turn observation. Keep instructions and grammar.
        dynamic = json.dumps(suffix, ensure_ascii=False)[1:-1]
        require(frame.count(dynamic) == 1, "Ambiguous dynamic content in the local request")
        stable = frame.replace(dynamic, "<current observation>")
        context = parse(suffix)
        with (directory / "wire").open("a") as log:
            log.write(json.dumps(dict(prefix=hashlib.sha256(stable.encode()).hexdigest(),
                                      permissions=context["permissions"])) + "\n")
        return request

    def decide(request, _):
        ctx = parse(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
        recent, goal = ctx["recent"], ctx["goal"]
        if goal == READ or (goal == STALE and not recent):
            if not recent:
                action = dict(op="inspect", path=SOURCE, start=1, end=1, query="")
            else:
                span = recent[-1]["result"]["span"]
                action = dict(op="finish", refs=[span], answer="Color is defined here.")
        elif goal == STALE and recent[-1]["op"] == "run":
            action = dict(op="finish", refs=[recent[0]["result"]["span"]], answer="Stale citation.")
        elif goal == STALE and "rejected" in recent[-1]["result"]:
            action = dict(op="finish", refs=[], answer="Prior citation rejected.")
        elif goal in (RUN, HOLD, SLOW, STALE):
            if goal == HOLD:
                (directory / "waiting").touch()
                wait_for(directory / "release")
            if not recent or (goal == STALE and recent[-1]["op"] == "inspect"):
                action = dict(op="run", name="host", cwd=str(sibling),
                              argv=[sys.executable, "-ISB", "-c", WAIT if goal == SLOW else WRITE])
            else:
                action = dict(op="finish", refs=[], answer="Marker written.")
        else:
            raise ValueError("Unexpected fixture request")
        # These fixed counts exercise the display. There is no cache report.
        return dict(action=action, input_tokens=3, output_tokens=1)

    peer.strict_object = capture
    peer.decide_fixture = decide
    sys.argv[1:] = [str(directory), "--memory-mib", "128", "--fixture"]
    peer.main()


@contextmanager
def launch(binary, home, env, expected=0):
    profile = home / "peer/profile.json"
    command = [binary, "chat", "--state", home / "state", "--provider", "local",
               "--local-profile", profile, "--help-level", "minimal"]
    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (26, 112))
        initial = termios.tcgetattr(slave)
        with subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave,
                              cwd=home / "project", env=env) as child:
            try:
                chat = Chat(master, child, False)
                chat.prompt(b"", None)
                chat.prompt(FIELDS, None)
                yield chat
                if expected == 0:
                    os.write(master, b"\x15/exit\r")
                require(child.wait(timeout=6) == expected, f"Unexpected chat exit {child.returncode}")
                require(termios.tcgetattr(slave) == initial, "Terminal settings leaked")
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)


def wire(home):
    path = home / "peer/wire"
    return list(map(json.loads, path.read_text().splitlines())) if path.exists() else []


def permit(chat, home, key):
    before = wire(home), set((home / "state").glob("*.bolt"))
    # The editor restores denied tasks for correction. Clear that draft.
    prompt = chat.step(b"\x15/permissions\r", b"then Enter")
    require(b"unsandboxed" in prompt, "Full access warning missing")
    type_code(chat.child, chat.fd, key.encode())
    rows = chat.prompt(b"", None)
    require((wire(home), set((home / "state").glob("*.bolt"))) == before,
            "A permission change sent a request or opened a task")
    return rows[-1]


def footer(key, n):
    counts = f"{3 * n} in · {n} out" if n else "in — · out —"
    return f"{LABELS[key]} · {n} requests · {counts} · cached —"


def grant(home, key):
    path, = (home / "state").glob("trust-*.v1")
    raw = path.read_bytes()
    require(len(raw) == 97 and raw[-1:] == key.encode(), "Unexpected trust record")
    return raw[:64], raw[64:96]


def matrix(binary, home, env):
    pairs = [a + b for a, b in zip(ROUTE, ROUTE[1:])]
    require(sorted(pairs) == sorted(a + b for a in LABELS for b in LABELS), "Incomplete matrix")
    marker = home / "sibling/marker"
    count = 0
    bindings, generations = set(), set()
    with launch(binary, home, env) as chat:
        for key in ROUTE:
            observed = permit(chat, home, key)
            require(observed == footer(key, count), f"Usage or selection changed {observed!r}")
            binding, generation = grant(home, key)
            bindings.add(binding)
            require(len(bindings) == 1 and generation not in generations, "Trust identity or generation drift")
            generations.add(generation)
            # A permitted project-relative read must still work after every
            # transition, including commands with a different working folder.
            chat.prompt(READ, footer(key, count + 2), "Color is defined here.")
            count += 2
            allowed = key == "f"
            cost = 2 if allowed else 1
            chat.prompt(RUN, footer(key, count + cost), "Marker written." if allowed else "Blocked")
            count += cost
            require(marker.exists() == allowed, "Unexpected host command authority")
            marker.unlink(missing_ok=True)
            observed = wire(home)
            require(len(observed) == count, "Extra model request")
            expected = dict(live=key in "sf", project_edits=key == "y", host_commands=allowed)
            if key == "s":
                expected.update(sandboxed=True, private_edits=True)
            require(all(row["permissions"] == expected for row in observed[-cost - 2:]),
                    "Permission projection is stale")
    # Switching access and starting new turns must leave the local request
    # envelope byte-identical for this fixture and explicitly fixed profile.
    hashes = {row["prefix"] for row in wire(home)}
    require(len(hashes) == 1, "Provider instructions or schema changed")
    return dict(transitions=pairs, generations=len(generations), requests=count,
                stable_envelopes=len(hashes), cache_reporting="unavailable")


def old_span(binary, home, env):
    marker = home / "sibling/marker"
    with launch(binary, home, env) as chat:
        permit(chat, home, "f")
        # The marker is in a different folder. The observed file is byte
        # identical but a live command must still invalidate its handle.
        chat.prompt(STALE, footer("f", 4), "Prior citation rejected.")
        require(marker.read_text() == "done", "Expected one sibling marker")
        marker.unlink()


def pending_reply(binary, home, env):
    with launch(binary, home, env) as active, launch(binary, home, env) as other:
        permit(active, home, "f")
        before = len(wire(home))
        binding, generation = grant(home, "f")
        os.write(active.fd, HOLD.encode() + b"\r")
        wait_for(home / "peer/waiting")
        try:
            permit(other, home, "f")
            rebound, renewed = grant(home, "f")
            require(binding == rebound and generation != renewed, "Expected a new generation only")
        finally:
            (home / "peer/release").touch()
        frame = active.step(b"", START)
        require(b"trust was revoked or changed" in frame and not (home / "sibling/marker").exists(),
                "A late result survived a replacement generation")
        require(len(wire(home)) == before + 1, "Late response was retried")
        # No new Full access capability can be reconstructed from disk.
        os.write(active.fd, b"\x15" + READ.encode() + b"\r")
        require(b"Trust this project?" in receive(active.fd, b"then Enter"), "Peer grant was inherited")
        active.step(b"\x03", START)
        require(len(wire(home)) == before + 1, "Cancelled confirmation spent tokens")


def running_child(binary, home, env, replacement):
    sibling = home / "sibling"
    prior = set((home / "state").glob("*.bolt"))
    before = len(wire(home))
    with launch(binary, home, env, expected=6) as active, launch(binary, home, env) as other:
        permit(active, home, "f")
        os.write(active.fd, SLOW.encode() + b"\r")
        wait_for(sibling / "started")
        binding, generation = grant(home, "f")
        permit(other, home, replacement)
        rebound, renewed = grant(home, replacement)
        require(binding == rebound and generation != renewed, "Missing generation replacement")
        # A revoked grant cannot deliver detailed task output. It must
        # disclose the uncertain effect and direct the user to this receipt.
        stopped = receive(active.fd, b"No retry.", 6)
        journal, = set((home / "state").glob("*.bolt")) - prior
        require(all(marker in stopped for marker in (
            b"Recovery required", b"trust was revoked or changed", b"Host commands may have changed files.",
            b"Review task " + journal.stem.encode(), b"Resolve the uncertain effect", b"No retry."))
            and b"Marker written." not in stopped, "Missing revocation warning or uncertain effect")
        with (sibling / "running").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not (sibling / "unexpected").exists(), "The child completed after permission changed")
        (sibling / "started").unlink()
    journal, = set((home / "state").glob("*.bolt")) - prior
    replay = subprocess.run([binary, "--json", "--state", home / "state", "explain", journal.stem],
                            cwd=home / "project", env=dict(PATH="", HOME=str(home)),
                            timeout=6, capture_output=True)
    event = events(replay.stdout, journal.stem)[-1]
    require(replay.returncode == 6 and event["exit"] == 6 and event["status"] == "unresolved",
            f"Expected an unresolved receipt. Got {list(event.keys())}")
    receipt = event["receipt"]
    require(any(p["status"] == "unresolved" and "Host command interrupted" in p["reason"]
                for p in receipt["reasons"]), "Missing interruption diagnostic from the private receipt")
    require(receipt["status"] == "unresolved" and len(receipt["unresolved_effects"]) == 1
            and receipt["host_commands"] == 1 and receipt["host_changes"] is None
            and receipt["after"] is None and receipt["usage"]["local_requests"] == 1,
            "Replay did not preserve the exact uncertain host effect")
    require(len(wire(home)) == before + 1, "Interrupted command was retried")


def exercise(binary, home):
    digest = sha(binary)
    (home / "sibling").mkdir()
    project = home / "project"
    project.mkdir()
    (project / SOURCE).write_bytes(BODY)
    env = dict(PATH="", HOME=str(home), LANG="C.UTF-8", TERM="xterm-256color",
               BOLT_TEST_UNRELATED="do not forward", BOLT_LOCAL_SECRET=secrets.token_hex(32))
    command = [sys.executable, "-ISB", HERE, "--worker", home / "peer"]
    with subprocess.Popen(command, cwd=home, stdout=subprocess.PIPE, env=env) as proc:
        try:
            require(select.select([proc.stdout], [], [], 5)[0] and
                    proc.stdout.readline().strip() == os.fsencode(home / "peer/profile.json"),
                    "Local fixture failed to start")
            summary = matrix(binary, home, env)
            old_span(binary, home, env)
            pending_reply(binary, home, env)
            for replacement in LABELS:
                running_child(binary, home, env, replacement)
            require((project / SOURCE).read_bytes() == BODY and len(list(project.iterdir())) == 1,
                    "Fixture project changed")
            require(sha(binary) == digest, "Binary changed during the fixture run")
            return dict(schema="bolt.permissions-test/2", binary=digest, script=sha(HERE),
                        inference=False, matrix=summary, prior_span="expired", late_reply="blocked",
                        child="stopped on downgrade and regrant, exit 6, no retry")
        finally:
            proc.terminate()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        args = parser.parse_args()
        with tempfile.TemporaryDirectory(prefix="bh-permissions-") as directory:
            print(json.dumps(exercise(args.binary.resolve(strict=True), Path(directory).resolve()), indent=2))

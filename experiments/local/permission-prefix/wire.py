"""Read-only chat fixture. The decoder never owns a connection to Bolt."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import pty
import secrets
import socket
import subprocess
import sys
import tempfile
import termios

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "formal"), str(ROOT / "integrations/local")]
import check_permissions_runtime as permissions
import peer
from compare import require

BINARY = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
MEMORY = 4096
ANSWER = "Color is defined here."
# The last turn follows /forget. It must have a fresh scope even though
# permission and model are the same as for the preceding read.
ROUTE = permissions.ROUTE
ACCESS = ROUTE + ROUTE[-1]
CALLS = 2 * len(ACCESS)


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def coordinates(i):
    turn, phase = divmod(i, 2)
    return dict(index=i, permission=ACCESS[turn], phase="finish" if phase else "inspect",
                epoch=int(turn == len(ROUTE)))


def expected_access(key):
    # Every submission uses explicit /ask, regardless of the session setting.
    access = dict(live=key in "sf", project_edits=False, host_commands=False)
    if key == "s":
        access.update(sandboxed=True, private_edits=False)
    return access


class Recorder:
    """Capture requests only after peer.exchange has authenticated the frame."""
    expiry = None  # No KV slot exists while gathering presentations.

    def __init__(self, pid, profile, key, poll):
        self.pid, self.profile, self.key, self.poll = pid, profile, key, poll
        self.requests = []
        self.rows = []

    def infer(self, request, checkpoint, pid, profile, key):
        checkpoint()
        i = len(self.requests)
        require(pid == self.pid and profile == self.profile and key == self.key and i < CALLS,
                "Wrong controller, profile or request count")
        require(set(request) == {"model", "prompt", "cache_scope", "max_tokens", "response_schema"}
                and request["model"] == MODEL and request["max_tokens"] == 4096
                and isinstance(request["response_schema"], dict), "Wrong local request")
        scope = request["cache_scope"]
        meta = coordinates(i)
        require(isinstance(scope, str) and len(scope) == 32 and set(scope) <= set("0123456789abcdef"),
                "Missing local cache identity")
        if i:
            changed = scope != self.requests[-1]["cache_scope"]
            require(changed == (i == len(ROUTE) * 2), "Unexpected cache identity transition")

        prompt = request["prompt"]
        start, sep, suffix = prompt.removesuffix("\n").rpartition("\n")
        require(sep and start and 0 < len(prompt.encode()) <= 65536, "Expected a bounded observation")
        state = peer.strict_object(suffix)
        require(state["mode"] == "ask" and state["goal"] == permissions.READ
                and state["permissions"] == expected_access(meta["permission"]),
                "Wrong question or current access")
        if i % 2 == 0:
            require(state["recent"] == [], "Unexpected initial tool results")
            action = dict(op="inspect", path=permissions.SOURCE, start=1, end=1, query="")
        else:
            result, = state["recent"]
            require(result["op"] == "inspect" and result["result"]["span"], "Missing source reference")
            action = dict(op="finish", refs=[result["result"]["span"]], answer=ANSWER)

        # Preserve the decoder's property order. Omit both dynamic data and
        # the private scope string. Never serialize or print the request log.
        stable = json.dumps([start + sep, request["response_schema"]], ensure_ascii=False, separators=(",", ":"))
        prefix = hashlib.sha256(stable.encode()).hexdigest()
        require(not i or self.rows[0]["prefix"] == prefix, "Instructions or ordered schema changed")
        self.rows.append(dict(meta, prefix=prefix, prompt_bytes=len(prompt.encode())))
        self.requests.append(request)
        return dict(action=action, input_tokens=0, output_tokens=0)

    def serve(self, listener):
        for _ in range(CALLS):
            conn, _ = listener.accept()
            with conn:
                require(peer.exchange(conn, self.profile, self.key, None, self),
                        "Local authentication or delivery failed")


@contextmanager
def terminal(binary, root, env):
    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (26, 112))
        before = termios.tcgetattr(slave)
        cmd = [binary, "chat", "--state", root / "state", "--provider", "local",
               "--local-profile", root / "peer/profile.json", "--help-level", "minimal",
               "--memory-mib", str(MEMORY + 1024), "--max-decisions", "2"]
        with subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave,
                              cwd=root / "project", env=env) as child:
            try:
                chat = permissions.Chat(master, child, False)
                chat.prompt(b"", None)
                chat.prompt(permissions.FIELDS, None)
                yield chat
                os.write(master, b"\x15/exit\r")
                require(child.wait(timeout=6) == 0 and termios.tcgetattr(slave) == before,
                        "Chat did not restore the terminal")
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)


def dialogue(chat, root, recorder):
    binding = None
    generations = set()
    for turn, key in enumerate(ACCESS):
        if turn == len(ROUTE):
            chat.prompt("/forget", None, "In-memory prompt history cleared")
        else:
            footer = permissions.permit(chat, root, key)
            require(footer.startswith(permissions.LABELS[key] + " "), "Selection not displayed")
            identity, generation = permissions.grant(root, key)
            if binding is None:
                binding = identity
            require(identity == binding and generation not in generations, "Unexpected grant identity")
            generations.add(generation)
        require(len(recorder.requests) == turn * 2, "A selection started a request")
        chat.prompt("/ask " + permissions.READ, None, ANSWER)
        require(len(recorder.requests) == turn * 2 + 2, "Missing decision")


def receipts(binary, root):
    tasks = list((root / "state").glob("*.bolt"))
    require(len(tasks) == len(ACCESS), "Wrong receipt count")
    for path in tasks:
        result = subprocess.run([binary, "--json", "--state", root / "state", "explain", path.stem],
                                cwd=root / "project", env=dict(PATH="", HOME=str(root)),
                                timeout=6, capture_output=True)
        record = permissions.events(result.stdout, path.stem)[-1]["receipt"]
        usage = record["usage"]
        require(result.returncode == 0 and record["status"] == "answered" and record["intent"] == "ask"
                and record["host_changes"] is False and not record.get("host_commands")
                and not record["unresolved_effects"] and usage["local_requests"] == 2
                and all(usage[name] == 0 for name in ("edits", "guest_attempts", "checks", "input_tokens",
                                                     "output_tokens", "codex_invocations", "api_key_calls")),
                "Unexpected behavior or usage in a scripted task")


@contextmanager
def presentations(binary):
    require(sha(binary) == BINARY and sha(peer.__file__) == PEER, "Use the pinned release and peer")
    with tempfile.TemporaryDirectory(prefix="bolt-kv-", dir="/tmp") as tmp:
        root = Path(tmp)
        project, private = root / "project", root / "peer"
        project.mkdir(mode=0o700)
        private.mkdir(mode=0o700)
        source = project / permissions.SOURCE
        source.write_bytes(permissions.BODY)
        key = secrets.token_bytes(32)
        env = dict(PATH="", HOME=tmp, LANG="C.UTF-8", TERM="xterm-256color", BOLT_LOCAL_SECRET=key.hex())
        profile = dict(schema="bolt.local/1", socket=str(private / "peer.sock"), model_sha256=MODEL,
                       memory_mib=MEMORY, reuse_prefix=True)
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(profile["socket"])
            listener.listen(1)
            listener.settimeout(8)
            (private / "profile.json").write_text(json.dumps(profile))
            with terminal(binary, root, env) as chat:
                recorder = Recorder(chat.child.pid, profile, key, chat.child.poll)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    worker = pool.submit(recorder.serve, listener)
                    try:
                        dialogue(chat, root, recorder)
                    finally:
                        worker.result(timeout=9)
                receipts(binary, root)
                require(source.read_bytes() == permissions.BODY and list(project.iterdir()) == [source],
                        "Fixture changed")
                # No dispatcher remains. Keep the client and profile alive
                # during numerical replay under the original identity.
                try:
                    yield recorder
                finally:
                    recorder.requests.clear()
                require(chat.child.poll() is None, "Controller exited during replay")
        require(sha(binary) == BINARY, "Changed binary")

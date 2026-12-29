#!/usr/bin/env python3
"""Attach one reviewed local reference to NymCode through a single-use MCP channel.

Use --probe to inspect the service or --check-profile to compare one local
selection. Run --review before --approve, with the same task after --.
Only use a trusted launcher, Python and nymcode installation.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve()
LIMIT = 4096
PROTOCOL = "2025-11-25"
SERVER = {"name": "nymcode-reference", "version": "1.0"}
TOOL = {
    "name": "reference.read",
    "description": "Read the exact local reference selected by the developer.",
    "inputSchema": {
        "type": "object", "additionalProperties": False, "required": ["sha256"],
        "properties": {"sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}},
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False},
}
# A release constant verified against the real client by scripts/test_mcp_library.py.
# Never adopt an inventory from an incoming connection.
INVENTORY = "69d0d7f36a4711f1886046b249cab607bed80d5d9a3dc7b8f399e062cabb2674"


def compact(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def profile(data):
    return {"schema": "bolt.mcp/1", "name": "reference", "principal": f"uid-{os.getuid()}",
            "inventory": INVENTORY, "tool": TOOL["name"], "arguments": {"sha256": digest(data)},
            "description": TOOL["description"], "read_only": True}


def message(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def serve(payload, channel, output):
    """Answer the four exact NymCode messages once. A probe never has a payload."""
    for method, index in (("initialize", 1), ("notifications/initialized", None),
                          ("tools/list", 2), ("tools/call", 3)):
        raw = channel.readline(65537)
        if not raw:
            return  # Probe, unused tool or cancelled client.
        if len(raw) > 65536 or not raw.endswith(b"\n"):
            raise ValueError("bad frame")
        req = json.loads(raw.decode(), object_pairs_hook=message)
        expected = {"jsonrpc": "2.0", "method": method}
        if index == 1:
            version = req["params"]["clientInfo"]["version"]
            if not isinstance(version, str) or not 1 <= len(version) <= 128:
                raise ValueError("invalid client")
            params = {"protocolVersion": PROTOCOL, "capabilities": {},
                      "clientInfo": {"name": "nymcode", "version": version}}
            result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}}, "serverInfo": SERVER}
        elif index == 2:
            params, result = {}, {"tools": [TOOL]}
        elif index == 3:
            # Do not consume the payload on a denied connection, a probe or
            # unused selection. The exact bytes never come from the project.
            data = payload.read(LIMIT + 1)
            if not 0 < len(data) <= LIMIT:
                raise ValueError("probe only")
            params = {"name": TOOL["name"], "arguments": {"sha256": digest(data)}}
            result = {"content": [{"type": "text", "text": data.decode()}]}
        if index is not None:
            expected.update(id=index, params=params)
        if compact(req) != compact(expected):
            raise ValueError("unexpected request")
        if index is not None:
            output.write(compact({"jsonrpc": "2.0", "id": index, "result": result}) + b"\n")
            output.flush()


class SelectionError(ValueError):
    """Safe to display. Never include user bytes or paths."""


def read_reference(path, project):
    """Read one owned text file without crossing a symlink or the checkout."""
    if (path.anchor != "/" or ".." in path.parts or path.name.startswith(".")
            or path.suffix.lower() not in (".txt", ".md")):
        raise SelectionError("Choose an absolute .txt or .md file outside the project.")
    directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open("/", directory)
    try:
        for part in path.parent.parts[1:]:
            child = os.open(part, directory, dir_fd=parent)
            os.close(parent)
            parent = child
            if os.path.samestat(os.fstat(parent), project.stat()):
                raise SelectionError("Select a reference outside the project.")
        before = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_uid != os.getuid()
                or before.st_mode & 0o022 or not 1 <= before.st_size <= LIMIT):
            raise SelectionError("Use one owned regular file of 1–4096 bytes without shared write access.")
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(before, os.fstat(fd)):
                raise SelectionError("The selected file changed.")
            data = stream.read(LIMIT + 1)
            after = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if (len(data) != before.st_size or not os.path.samestat(before, after)
                    or before.st_ctime_ns != os.fstat(fd).st_ctime_ns):
                raise SelectionError("The selected file changed.")
    finally:
        os.close(parent)
    text = data.decode()
    if not text.strip() or any(not c.isprintable() and c not in "\t\n\r" for c in text):
        raise SelectionError("Select a nonempty, plain UTF-8 reference.")
    # This is only an early check. NymCode independently screens decoded MCP data.
    if text.strip().startswith(("{", "[")) and text.strip().endswith(("}", "]")):
        raise SelectionError("Use plain prose for a reference. Structured documents are unsupported.")
    if re.search(r"(?i)client_secret|access_token|refresh_token|session_token|-----BEGIN |authorization:|bearer |ghp_|github_pat_|xoxb-|sk-[\w-]{10,}|"
                 r"sk-(?:proj|ant)-|(?:akia|absk)\w{16}|(?:secret|password|api[_-]?key|token|cookie)\s*[:=]|"
                 r"[a-z0-9_+/-]{44,}", text):
        raise SelectionError("Withheld a possible credential. Use public reference text only.")
    return data


def environment(provider):
    keys = ["HOME", "XDG_STATE_HOME", "NYMCODE_MANAGED_POLICY", "LANG", "LC_ALL", "TERM", "NO_COLOR"]
    if provider == "chatgpt":
        keys += ["DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY"]
    if provider == "local":
        keys.append("NYMCODE_LOCAL_SECRET")
    if provider == "bedrock":
        keys.append("AWS_BEARER_TOKEN_BEDROCK")
    return {"PATH": "/usr/bin:/bin", **{key: os.environ[key] for key in keys if key in os.environ}}


def supervise(nymcode):
    # A terminal sends Ctrl-C to NymCode directly. Keep the launcher alive while
    # chat handles it. Forward termination also when addressed only to us.
    def forward(signum, _frame):
        if signum != signal.SIGINT or not os.isatty(0):
            nymcode.send_signal(signum)

    saved = {sig: signal.signal(sig, forward) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        status = nymcode.wait()
    finally:
        for sig, action in saved.items():
            signal.signal(sig, action)
    return status if status >= 0 else 128 - status


def launch(argv, env, data):
    """Give the fixed service no project paths, inherited environment or terminal."""
    client, peer = socket.socketpair()
    with client, peer:
        if client.fileno() < 3 or peer.fileno() < 3:
            raise SelectionError("Start the launcher with standard descriptors open.")
        # A separate anonymous pipe carries the immutable reviewed bytes. The
        # MCP pair carries only protocol frames, including during discovery.
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb") as writer:
            service = subprocess.Popen(
                [sys.executable, "-IS", HERE, "--serve", str(read_fd)], cwd="/", env={},
                stdin=peer, stdout=peer, stderr=subprocess.DEVNULL, pass_fds=(read_fd,),
                start_new_session=True,
            )
            peer.close()
            reader.close()
            try:
                # Never wait for a reader that itself needs an MCP request.
                os.set_blocking(write_fd, False)
                if os.write(write_fd, data) != len(data):
                    raise SelectionError("Reference did not fit the private transfer pipe.")
                writer.close()
                fd = client.fileno()
                with subprocess.Popen(argv, env=dict(env, NYMCODE_MCP_FD=str(fd)), pass_fds=(fd,)) as nymcode:
                    client.close()
                    return supervise(nymcode)
            finally:
                client.close()
                try:
                    service.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    service.kill()
                    service.wait()


@contextmanager
def profile_file(selected, project):
    """Keep one digest-only selection outside the project for this invocation."""
    temp = Path("/tmp").resolve(strict=True)
    if temp.is_relative_to(project):
        raise SelectionError("Temporary profile must be outside the project.")
    with TemporaryDirectory(dir=temp, prefix="nymcode-reference-") as tmp:
        selection = Path(tmp) / "selection.json"
        with os.fdopen(os.open(selection, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(compact(selected))
        yield selection


def main(arguments):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("nymcode", type=Path, help="Trusted absolute NymCode binary")
    parser.add_argument("--base", type=Path, required=True, help="Project root")
    parser.add_argument("--reference", type=Path, help="Owned, external .txt or .md file (4096 bytes maximum)")
    parser.add_argument("--provider", choices=["session", "local", "chatgpt", "bedrock"])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true", help="Ask NymCode for the inventory, without any reference")
    mode.add_argument("--check-profile", action="store_true",
                      help="Check the selected --reference profile without sending its text or calling a tool")
    mode.add_argument("--review", action="store_true", help="Print the profile and approval ID without dispatch")
    mode.add_argument("--approve", metavar="ID", help="Approve these bytes and task. Append -- ask … or -- chat …")
    split = arguments.index("--") if "--" in arguments else len(arguments)
    options = parser.parse_args(arguments[:split])
    task = arguments[split + 1:]
    if sys.platform not in ("linux", "darwin") or "NYMCODE_MCP_FD" in os.environ:
        parser.error("Use Linux or macOS without a preselected MCP connection.")
    base = options.base.resolve(strict=True)
    nymcode = options.nymcode.resolve(strict=True)
    if (not options.nymcode.is_absolute() or not nymcode.is_file() or not base.is_dir()
            or HERE.is_relative_to(base) or nymcode.is_relative_to(base)):
        parser.error("Use a project directory and a trusted launcher and absolute nymcode outside it.")
    env = environment(options.provider)
    if options.probe:
        if options.reference or options.provider or task:
            parser.error("A probe takes no reference, provider or task.")
        return launch([nymcode, "mcp-probe", "--base", base, "--json"], env, b"")
    if options.check_profile:
        if not options.reference or options.provider or split < len(arguments):
            parser.error("A profile check requires --reference and takes no provider or task.")
        selected = profile(read_reference(options.reference, base))
        with profile_file(selected, base) as selection:
            argv = [nymcode, "--bare", "mcp-probe", "--base", base, "--mcp-server", selection, "--json"]
            # The service gets an empty pipe even if a client unexpectedly tries to call it.
            return launch(argv, env, b"")
    if (not options.reference or not options.provider or task[:1] not in (["ask"], ["chat"])
            or any(arg.split("=", 1)[0] in ("--base", "--provider", "--mcp-server", "--codex") for arg in task)):
        parser.error("Supply --reference, --provider and -- ask … or -- chat … without overriding the selection.")
    if options.provider == "session" and task[0] == "chat":
        parser.error("Use ask for attached session input. Chat owns the terminal.")
    data = read_reference(options.reference, base)
    selected = profile(data)
    scope = {"schema": "bolt.reference/1", "nymcode": str(nymcode), "project": str(base),
             "reference": str(options.reference), "bytes": len(data), "command": task[0],
             "provider": options.provider, "profile": selected}
    approval = digest(compact([scope, task, os.getcwd(), env.get("NYMCODE_MANAGED_POLICY")]))
    if options.review:
        # The user reviews the text locally. Do not copy contents or task text to logs.
        print(json.dumps(dict(scope, approval=approval), indent=2))
        return 0
    if options.approve != approval:
        parser.error("Approval does not match this reference and task. Review the selection again.")
    with profile_file(selected, base) as selection:
        argv = [nymcode, "--bare", task[0], "--base", base, "--mcp-server", selection,
                "--provider", options.provider, *task[1:]]
        return launch(argv, env, data)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--serve":
            with os.fdopen(int(sys.argv[2]), "rb") as config:
                serve(config, sys.stdin.buffer, sys.stdout.buffer)
        else:
            raise SystemExit(main(sys.argv[1:]))
    except SelectionError as error:
        print(error, file=sys.stderr)
        raise SystemExit(2)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        print("Local reference unavailable. Check the file, permissions and trusted paths.", file=sys.stderr)
        raise SystemExit(2)

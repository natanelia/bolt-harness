#!/usr/bin/env python3
"""Drive the one-command Linux local launcher with a private synthetic project."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_chat import terminal
from check_statusline import Chat, START, AT_INPUT, lines, require

LAUNCHER = HERE.parent / "integrations/local/chat.py"


def permission(chat, key, name):
    choices = chat.step(b"\x15/permissions\r", b"then Enter")
    require(b"[s] Sandboxed" in choices and b"[r] Read only" in choices, "Permission choices unavailable")
    require(os.write(chat.fd, key) == 1, "Short key")
    time.sleep(.14)
    require(os.write(chat.fd, b"\r") == 1 and name in chat.prompt(b"", None)[-1], "Wrong permission")


def answer(fd, timeout, goal):
    require(os.write(fd, goal) == len(goal), "Short input")
    data = bytearray()
    deadline = time.monotonic() + timeout
    while not (data.count(START) >= 2 and AT_INPUT.search(data)):
        left = deadline - time.monotonic()
        require(left > 0 and select.select([fd], [], [], left)[0], "Chat did not settle")
        part = os.read(fd, 8192)
        require(part and len(data) + len(part) < 65536, "Unbounded or lost terminal response")
        data.extend(part)
    return bytes(data)


def child_process(pid):
    argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    profile = Path(os.fsdecode(argv[argv.index(b"--local-profile") + 1]))
    require(profile.parent.name.startswith("bolt-chat-"), "Wrong selected profile")
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        s.connect(str(profile.parent / "peer.sock"))
        peer, uid, _ = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        require(peer > 0 and uid == os.geteuid() and s.recv(1) == b"", "Unexpected client accepted")
    return Path(f"/proc/{peer}")


def reap(child):
    with os.fdopen(os.pidfd_open(int(child.name)), "rb") as handle:
        require(select.select([handle], [], [], 8)[0], "Peer survived controller exit")
    _, status = os.waitpid(int(child.name), 0)
    require(status == 0, "Unclean peer exit")


MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"


class AbruptExit(Exception):
    pass


def prepare(exe, command, root, project):
    profile = root / "local.json"
    result = subprocess.run([sys.executable, *command, "--save-profile", profile], env={"HOME": str(root)},
                            stdin=subprocess.DEVNULL, capture_output=True, cwd=project, timeout=30)
    require(result.returncode == 0 and (profile.stat().st_mode & 0o777) == 0o600, "Could not prepare profile")
    data = json.loads(profile.read_bytes())
    require(set(data) == {"schema", "fixture", "model", "python", "bolt", "bridge", "gguf", "metadata",
                          "reuse_prefix", "guided", "threads", "memory_mib"}, "Unexpected state persisted")
    require(data["schema"] == "bolt.local.launch/1", "Invalid profile schema")
    require(data["fixture"] is ("--fixture" in command), "Changed route type")
    if data["gguf"]:
        require(data["model"] == MODEL, "Wrong model identity")
    return exe.resolve(strict=True), [str(profile)]


def run(args, crash):
    with tempfile.TemporaryDirectory(prefix="bolt-test-") as tmp:
        root = Path(tmp)
        project = root / "project"
        project.mkdir()
        label = project / "label.ts"
        original = b"export const color = 'Grey';\n"
        label.write_bytes(original)
        # An import in the caller's project must never become the model runtime.
        (project / "llama_cpp.py").write_text('raise RuntimeError("project import")\n')
        argv = ["-IB", str(LAUNCHER), str(args.binary.resolve(strict=True))]
        if args.fixture:
            argv += ["--fixture"]
        else:
            argv += ["--gguf", str(args.gguf.resolve(strict=True)), "--sha256", MODEL,
                     "--reuse-prefix", "--guided"]
        worker = None
        executable, argv = (prepare(args.launcher, argv, root, project) if args.launcher else (sys.executable, argv))
        try:
            with terminal(executable, root, argv) as (proc, fd, _):
                chat = Chat(fd, proc, False)
                require("Local" in chat.prompt(b"", None)[-1], "Missing local provider")
                require((Path(f"/proc/{proc.pid}/exe")).samefile(args.binary), "Launcher still running")
                worker = child_process(proc.pid)
                profile = (worker / "cwd").resolve(strict=True)
                require(profile.name.startswith("bolt-chat-") and not profile.is_relative_to(root), "Wrong directory")
                require((profile.stat().st_mode & 0o777) == 0o700, "Unprotected directory")
                if args.launcher:
                    require((worker / "exe").samefile(executable), "Interpreter started before first request")
                settings = json.loads((profile / "profile.json").read_bytes())
                require(settings.get("reuse_prefix", False) is bool(args.gguf), "Wrong retention")
                require("BOLT_LOCAL_SECRET" not in (worker / "environ").read_text(), "Worker key in environment")
                require("libllama" not in (worker / "maps").read_text(), "Early native runtime")
                if args.gguf:
                    require(settings["model_sha256"] == MODEL, "Wrong model pin")
                    require(str(args.gguf.resolve()) not in (worker / "maps").read_text(), "Weights mapped at idle")
                permission(chat, b"s", "Sandboxed")
                permission(chat, b"r", "Read only")
                if args.launcher:
                    require((worker / "exe").samefile(executable), "Permission change activated model peer")
                    if args.gguf:
                        for pid in (Path(f"/proc/{proc.pid}"), worker):
                            counters = dict(row.split(": ") for row in (pid / "io").read_text().splitlines())
                            require(int(counters["rchar"]) < 8 * 1024**2, "Model read at startup")
                if crash:
                    proc.kill()
                    raise AbruptExit
                if args.fixture or args.infer:
                    goal = (b"Where is the label defined?\r" if args.fixture else
                            b"What value does color have? Cite the declaration.\r")
                    result = answer(fd, 8 if args.fixture else 300, goal)
                    if args.launcher:
                        require((worker / "exe").samefile(sys.executable), "Expected the selected interpreter")
                    if args.fixture:
                        require(b"The label is defined in the cited file." in result and b"label.ts:1" in result,
                                "Missing fixture or citation")
                    else:
                        require("libllama" in (worker / "maps").read_text(), "Native runtime never loaded")
                        require(str(args.gguf.resolve()) in (worker / "maps").read_text(), "Wrong mapping")
                        print(json.dumps(dict(citation=b"label.ts:1" in result, expected_value=b"Grey" in result,
                                              native=True)))
                require(label.read_bytes() == original, "Unexpected edit")
                require(os.write(fd, b"\x15/exit\r") == 7, "Short exit")
        except AbruptExit:
            require(crash, "Unexpected crash")
        finally:
            if worker:
                reap(worker)
                require(not profile.exists(), "Leftover private profile")
        require(label.read_bytes() == original, "Changed after exit")
        print("Clean after", "SIGKILL" if crash else "/exit", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--launcher", type=Path, help="Also check native deferred startup using a saved profile")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture", action="store_true")
    group.add_argument("--gguf", type=Path, help="The pinned local Qwen CPU file. Startup only by default.")
    parser.add_argument("--infer", action="store_true", help="Send one synthetic question to local weights.")
    args = parser.parse_args()
    if args.infer and not args.gguf:
        parser.error("--infer needs --gguf")
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Need a child subreaper")
    for crash in (True, False):
        run(args, crash)


if __name__ == "__main__":
    main()

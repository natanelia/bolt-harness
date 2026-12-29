#!/usr/bin/env python3
"""Test-only barrier between local intent sync and disclosure of synthetic sibling source."""
import os
from pathlib import Path
import socket
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_chat import terminal
from check_statusline import Chat, require


def decide(state, root):
    (root/"seen").touch()
    item, = state["recent"]
    require(state["permissions"]["sandboxed"] and item["result"]["text"]==case.SOURCE, "Unexpected input")
    return case.reply("Current selection.", item["result"]["span"])


def verify(binary, root, env, stale):
    args = ["--ignored", "--exact", "agent::sandbox::recheck_after_intent", "--nocapture", "--test-threads", "1"]
    opts = dict(NYMCODE_LOCAL_SECRET=env["NYMCODE_LOCAL_SECRET"], NYMCODE_SELECTION_TEST="stale" if stale else "unchanged")
    source = root/"other/rate.py"
    with socket.socket(socket.AF_UNIX) as server:
        server.settimeout(12)
        server.bind(str(root/"sync.sock"))
        server.listen(1)
        with terminal(binary,root,args,**opts) as (proc,fd,_):
            with server.accept()[0] as gate:
                gate.settimeout(8)
                chat = Chat(fd, proc, False)
                chat.prompt(b"",None)
                case.authorize(chat,"s")
                os.write(fd,b"Read @../other/rate.py:1\r")
                require(gate.recv(9,socket.MSG_WAITALL)==b"persisted", "No durable intent")
                require(not (root/"seen").exists(), "Source sent before durability")
                if stale:
                    prev = source.stat()
                    source.write_text("RATE = 41\n")
                    os.utime(source,ns=(prev.st_atime_ns,prev.st_mtime_ns))
                gate.sendall(b"\1")
                chat.prompt(b"",None,"A sandbox input changed" if stale else "Current selection.")
                require((root/"seen").exists() != stale, "Stale input sent or fresh input withheld")
                os.write(fd,b"\x15/exit\r")
                require(source.read_text()==("RATE = 41\n" if stale else case.SOURCE), "External change lost")
    return {}


if __name__ == "__main__":
    case.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        case.decide = decide
        case.fixture(Path(sys.argv[2]))
    else:
        for stale in [False,True]:
            case.run(Path(sys.argv[1]).resolve(strict=True),stale,check=verify)
        print("After sync: unchanged source delivered once, changed source withheld before the model.")

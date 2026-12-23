"""Shared JSON Lines framing and process lifetime for local read-only sessions."""
from pathlib import Path
import subprocess
import time
import json

from measure_cli import require

HERE = Path(__file__).resolve().parent
clock = time.monotonic_ns


def encode(request):
    return json.dumps(request,separators=(",",":")).encode()+b"\n"


def read_json(peer):
    line = peer.stdout.readline(512*1024)
    require(line.endswith(b"\n"), "Missing complete reply from "+str(peer.args[0]))
    return json.loads(line)


def response(peer):
    frames = []
    for _ in range(10):
        item = read_json(peer)
        frames.append(item)
        if item["event"] in ("decision_required","terminal"):
            return frames
    raise ValueError("No prompt or terminal event")


def start_peer(command,project,env):
    p = subprocess.Popen(command,cwd=project,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    return p


def stop(peer):
    if peer.poll() is None:
        peer.kill()
    peer.wait()
    peer.stdin.close()
    peer.stdout.close()


def close(peer):
    peer.stdin.close()
    require(peer.stdout.read(1)==b"" and peer.wait()==0,"Extra output or bad exit")
    peer.stdout.close()


def timeout(*args):
    raise TimeoutError("Local file tool exceeded the 20-second safety limit")

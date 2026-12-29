"""One warm prompt and ten simultaneous open chats. Linux, signed out, no provider."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import platform
import pty
import select
import subprocess
import tempfile
import termios
import time

from check_release14 import EXECUTABLE, VERSION


@contextlib.contextmanager
def chat(binary, root):
    with tempfile.TemporaryDirectory(dir=root) as home:
        master, slave = pty.openpty()
        try:
            termios.tcsetwinsize(slave, (30, 88))
            env = dict(HOME=home, PATH="/usr/bin:/bin", LANG="C.UTF-8", TERM="xterm-256color")
            start = time.monotonic_ns()
            child = subprocess.Popen([binary], cwd=home, env=env, stdin=slave, stdout=slave, stderr=slave)
            try:
                output = b""
                while len(output) < 16384 and select.select([master], [], [], 3)[0]:
                    output += os.read(master, 4096)
                    if output.endswith(b"\x1b[3A\r\x1b[3C") and b"\x1b[?2004h" in output:
                        break
                else:
                    raise RuntimeError(f"Missing ready prompt: {output[-150:]!r}")
                yield child, time.monotonic_ns() - start
                os.write(master, b"/exit\r")
                if child.wait(timeout=3) != 0:
                    raise RuntimeError("chat failed")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        finally:
            os.close(master)
            os.close(slave)


def pss(child):
    lines = Path(f"/proc/{child.pid}/smaps_rollup").read_text().splitlines()
    value, = (int(x.split()[1]) for x in lines if x.startswith("Pss:"))
    if child.poll() is not None or value <= 0:
        raise RuntimeError("Invalid live controller sample")
    return value


def sample(binary):
    with tempfile.TemporaryDirectory() as root, contextlib.ExitStack() as stack:
        first, ns = stack.enter_context(chat(binary, root))
        single = pss(first)
        peers = [first] + [stack.enter_context(chat(binary, root))[0] for _ in range(9)]
        return dict(prompt_ns=ns, solo_kib=single, ten_kib=[pss(p) for p in peers])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    target = args.binary.resolve(strict=True)
    if hashlib.sha256(target.read_bytes()).hexdigest() != EXECUTABLE:
        raise ValueError("Expected released Linux alpha.14 binary")
    sample(target)
    info = dict(version=VERSION, binary=EXECUTABLE, machine=platform.machine(), kernel=platform.release(),
                cpu=next(x.split(":")[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                         if x.startswith("model name")), cpu_max=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                cpus=sorted(os.sched_getaffinity(0)), load=os.getloadavg(), driver=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    info["samples"] = [sample(target) for _ in range(100)]
    info["end_load"] = os.getloadavg()
    with args.out.open("x") as out:
        json.dump(info, out, separators=(",", ":"))
        out.write("\n")

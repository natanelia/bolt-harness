#!/usr/bin/env python3
"""Probe disposable guests through the public independent checker on synthetic inputs."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time

from compare import require, sha, terminal

# Only bh passes these literal bytes to an offline guest. Nothing imports
# the generated project, or runs a project command, on the host.
PROBE = '''import os
import resource
import time

def observe(x):
    if not x:
        return "preserved"
    assert os.getuid() == os.getgid() == 65534 and os.getgroups() == []
    assert os.getcwd() == "/src" and os.environ.get("HOME") == "/tmp"
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == (64, 64)
    assert resource.getrlimit(resource.RLIMIT_NPROC) == (16, 16)
    assert resource.getrlimit(resource.RLIMIT_CPU) == (14, 14)
    assert resource.getrlimit(resource.RLIMIT_FSIZE) == (131072, 131072)
    assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
    assert resource.getrlimit(resource.RLIMIT_AS) == (2147483648, 2147483648)
    with open("/proc/self/status") as f:
        status = dict(line.split(":", 1) for line in f if ":" in line)
    assert int(status["NoNewPrivs"]) == 1 and int(status["CapEff"], 16) == 0
    with open("/proc/net/dev") as f:
        assert {line.split(":")[0].strip() for line in f if ":" in line} == {"lo"}
    assert not os.access("/task.json", os.W_OK)
    assert not os.access("/src/probe.py", os.W_OK)
    assert not os.path.exists("/run/docker.sock")
    assert abs(time.time() - x) < 170
    # A reused writable layer or process would fail on the second open.
    with open("/tmp/one-use", "x") as f:
        f.write("fixture")
    return "broken"
'''


def run(binary, root, expected, number):
    project = root/"code"
    actions = [binary, "--state", root/"state", "--json", "check", "--base", project,
               "--file", "probe.py", "--contract", root/"contract.json", "--patch", root/"change.patch"]
    cases = [dict(name="probe", args=[int(time.time())], before="broken", after="repaired"),
             dict(name="neighbor", args=[0], before="preserved", after="preserved")]
    contract = dict(kind="function", entry="probe.py", function="observe", cases=cases)
    (root/"contract.json").write_text(json.dumps(contract), encoding="utf-8")
    original = PROBE
    if expected == "partial":
        # Unknown expected bytes must stop before the candidate. Two different
        # samples can detect a repeated stream but cannot prove RNG quality.
        original = original.replace('return "broken"', 'return os.urandom(16).hex()')
    candidate = original.replace('return "broken"', 'return "repaired"')
    if expected == "failed":
        candidate = candidate.replace('return "preserved"', 'return "repaired"')
    if expected == "partial":
        candidate = candidate.replace("return os.urandom(16).hex()", 'return "repaired"')
    file = project/"probe.py"
    file.write_bytes(original.encode())
    patch = difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                                 "a/probe.py", "b/probe.py")
    (root/"change.patch").write_bytes("".join(patch).encode())
    result = subprocess.run(actions, stdin=subprocess.DEVNULL, capture_output=True, timeout=200)
    r = terminal(result.stdout)[-1]["receipt"]
    require(r["status"] == expected and r["exit"] == result.returncode ==
            {"verified": 0, "failed": 1, "partial": 5}[expected],
            f"Probe {number} returned {r['status']} instead of {expected}. Task {r['task']}")
    require(not r["unresolved_effects"] and not r["host_changes"] and
            r["provider"] == "none" and r["usage"]["decisions"] == 0 and
            r["usage"]["guest_attempts"] == r["usage"]["checks"] == (1 if expected == "partial" else 2)
            and file.read_bytes() == original.encode(), "Unexpected effect or skipped work")
    if expected == "partial":
        nonce = r["before"]["example"]["actual"]
        require(r["candidate"] is None and r["after"] is None and r["before"]["failures"] == ["probe"] and
                isinstance(nonce, str) and len(bytes.fromhex(nonce)) == 16, "Unexpected random probe")
        observed = hashlib.sha256(bytes.fromhex(nonce)).digest()
    else:
        require(not r["before"]["failures"] and r["after"]["failures"] ==
                ([] if expected == "verified" else ["neighbor"]), "Unexpected witness")
        observed = None
    return dict(task=r["task"], status=expected, guest_attempts=r["usage"]["guest_attempts"],
                checker=r["checker"], runner=r["runner"], elapsed_us=r["elapsed_us"]), observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    results = []
    values = set()
    with args.out.open("x",encoding="utf-8") as out, tempfile.TemporaryDirectory(prefix="bh-guest-") as tmp:
        root = Path(tmp)
        (root/"code").mkdir()
        try:
            for index, expected in enumerate(("verified", "failed", "partial", "partial")):
                row, value = run(binary, root, expected, index)
                if value is not None:
                    values.add(value)
                results.append(row)
                print(f"Probe {index+1} reached {expected}", flush=True)
            require(len(values) == 2, "Separate guests returned identical random data")
            require(len({(x["checker"],x["runner"]) for x in results}) == 1, "Pinned context changed")
        except BaseException:
            if (root/"state").exists():
                hold = Path(tempfile.mkdtemp(prefix="bh-hold-",dir=root.parent))/"state"
                (root/"state").rename(hold)
                print(f"Private probe state preserved at {hold}", flush=True)
            raise
        json.dump(dict(schema="bolt.guest-probes/1", binary=sha(binary), script=sha(Path(__file__)),
                       trials=results, distinct_random_samples=len(values),
                       boundaries=["limits", "uid", "no_new_privs", "interfaces", "read_only_source",
                                   "wall_clock", "private_tmp", "unchanged_host", "adjacent_behavior"]),
                  out,sort_keys=True,indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()

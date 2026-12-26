#!/usr/bin/env python3
"""Exercise both pipes and a live Bolt terminal with a private synthetic peer."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

from check_chat import PROMPT, receive, terminal

CLIENT = Path(__file__).resolve().parents[1] / "tests/fixtures/codex_cli.py"
MIB = 1024 * 1024
PRIVATE = [b"private-fixture-sentinel", b"synthetic-only"]


def identity(binary):
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    here = Path(__file__)
    drivers = {p.name: digest(p) for p in (here, here.with_name("check_chat.py"), CLIENT)}
    return dict(binary=digest(binary), drivers=drivers)


def rss(pid):
    try:
        memory = Path(f"/proc/{pid}/smaps_rollup").read_text()
    except OSError:
        return None
    return next((int(line.split()[1]) for line in memory.splitlines() if line.startswith("Pss:")), None)


@contextmanager
def scope(arm, mib):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"project/src").mkdir(parents=True)
        source = root/"project/src/view.ts"
        before = b"export const label = 'Grey';\n"
        source.write_bytes(before)
        stub = root/f"{arm}-{mib}"
        shutil.copyfile(CLIENT, stub)
        stub.chmod(0o700)
        args = ["--provider", "codex", "--codex", str(stub), "--model", "test-coding", "--file", "src/view.ts"]
        yield root, args, stub.with_suffix(".progress")
        assert source.read_bytes() == before
        for file in (root/"state").rglob("*"):
            if file.is_file():
                body = file.read_bytes()
                assert not any(marker in body for marker in PRIVATE)


def run(binary, root, code, args):
    cmd = [binary, "--json", "--state", root/"state", *args]
    result = subprocess.run(cmd, cwd=root/"project", capture_output=True, timeout=180,
                            env=dict(HOME=str(root), PATH="", TERM="dumb", LANG="C.UTF-8"))
    assert not any(marker in result.stdout + result.stderr for marker in PRIVATE)
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert result.returncode == code and len(rows)>0, (result.returncode, result.stdout[-1024:], result.stderr[-256:])
    assert rows[-1]["event"] == "terminal" and sum(row["event"] == "terminal" for row in rows)==1
    return rows


def evidence(binary, root, mib, duplex):
    task, = (root/"state").glob("*.bolt")
    rows = run(binary, root, 6 if duplex else 0, ["explain",task.stem])
    metrics = [r["data"]["metrics"] for r in rows if r.get("operation")=="timing" and r["data"]["operation"]=="codex"]
    v = rows[-1]["receipt"]
    assert not v["host_changes"]
    assert v["status"] == ("unresolved" if duplex else "answered")
    assert len(metrics) == (1 if duplex else 2)
    m = metrics[0]
    size = mib*MIB
    assert m["bytes_err"] == size and m["truncated"]
    diag = m["diagnostics"]
    assert diag["withheld"] and diag["invalid_utf8_at"] is None and diag["category"] is None
    offset = (mib//2)*MIB-4096
    assert diag["focus"] == [offset, offset+16384]
    assert diag["lost"] == [[4096,offset],[offset+16384,size-32768]]
    if duplex:
        header = sum(len(json.dumps(event).encode())+1 for event in [
            dict(type="thread.started",thread_id="fixture-thread"), dict(type="turn.started")])
        assert m["bytes_out"] >= size and m["stdout_lost"] == [header+96*1024,m["bytes_out"]]
        assert len(v["unresolved_effects"])==1 and v["usage"]["edits"]==0
    else:
        assert not m.get("stdout_lost") and not v["unresolved_effects"]
    return dict(status=v["status"], metrics=m, memory=v["memory"], elapsed_us=v["elapsed_us"])


def interactive(binary, mib, samples):
    with scope("stream",mib) as (root,args,progress):
        with terminal(binary, root, ["--state",root/"state","chat",*args]) as (child, fd, _):
            receive(fd,PROMPT)
            start = time.monotonic_ns()
            os.write(fd,b"Find label\r")
            marks = []
            stop = time.monotonic() + 150
            for i in range(samples):
                threshold = 1 + i*(mib-2)//samples
                while not progress.exists() or progress.stat().st_size < threshold:
                    if time.monotonic() > stop or child.poll() is not None:
                        raise RuntimeError("Synthetic provider stopped before the terminal samples.")
                    time.sleep(.0005)
                before = progress.stat().st_size
                assert before<mib, "Sample was outside the flood"
                # The task owns the foreground. Measure the kernel's cooked
                # echo while cancellation is available, independently of
                # the active editor tested by check_chat.py.
                now = time.monotonic_ns()
                os.write(fd,b"~")
                received = receive(fd,b"~")
                after = time.monotonic_ns()
                assert not any(b in received for b in PRIVATE)
                marks.append(dict(at_mib=before, echo_us=(after-now)//1000, pss_kib=rss(child.pid)))
            os.write(fd,b"\x15")
            result = receive(fd, PROMPT,timeout=150)
            assert not any(b in result for b in PRIVATE)
            elapsed = (time.monotonic_ns()-start)//1000
            os.write(fd,b"/exit\r")
        assert progress.stat().st_size == mib
        return dict(echo=marks,command_us=elapsed,**evidence(binary,root,mib,False))


def dual(binary,mib):
    with scope("duplex",mib) as (root,args,progress):
        start = time.monotonic_ns()
        run(binary,root,6,["ask","Find label",*args])
        elapsed = (time.monotonic_ns()-start)//1000
        assert progress.stat().st_size == progress.with_suffix(".second").stat().st_size == mib
        return dict(command_us=elapsed,**evidence(binary,root,mib,True))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--mib",type=int,default=500)
    p.add_argument("--samples",type=int,default=100)
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    if not __debug__ or not (4 <= a.mib <= 512 and 1 <= a.samples <= min(200,a.mib-2)):
        p.error("Enable assertions and use 4–512 MiB with 1–200 samples and two MiB of headroom")
    binary = a.binary.resolve(strict=True)
    inputs = identity(binary)
    report = dict(schema="bolt.streams/1", **inputs,
                  machine=platform.machine(), os=platform.system(), kernel=platform.release(), mib=a.mib,
                  scope="Synthetic legacy adapter, no account. Cooked PTY echo during one task. Controller memory excludes the producer and kernel buffers.")
    report["optional"] = interactive(binary,a.mib,a.samples)
    samples = sorted(v["echo_us"] for v in report["optional"]["echo"])
    print("PTY samples", len(samples), "echo p95",samples[(95*len(samples)-1)//100], "us",flush=True)
    report["required"] = dual(binary,a.mib)
    print("Concurrent required-stream overflow left usage unresolved and stopped tool dispatch.")
    if inputs != identity(binary):
        raise ValueError("Changed executable, driver or synthetic peer during capture")
    with a.out.open("x") as out:
        json.dump(report,out,indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()

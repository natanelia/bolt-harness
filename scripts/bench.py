"""Exercise bh as an installed CLI. All fixtures and receipts stay under a temp directory."""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time


def summary(samples):
    return {"n": len(samples), "p50_ms": round(statistics.median(samples), 3),
            "p95_ms": round(sorted(samples)[math.ceil(.95 * len(samples)) - 1], 3),
            "raw_ms": [round(x, 3) for x in samples]}


def sample(command, count):
    times = []
    for _ in range(count + 1):
        start = time.perf_counter()
        result = subprocess.check_output(command, timeout=120)
        times.append((time.perf_counter() - start) * 1000)
    return summary(times[1:]), result


def fixture(folder, count):
    folder.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Bolt Benchmark",
                                        "-c", "user.email=bench@example.invalid",
                                        "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
                                        *args], cwd=folder)

    git("init", "-q", "--template=")
    for i in range(count):
        directory = folder / f"pkg{i // 100}"
        directory.mkdir(exist_ok=True)
        (directory / f"f{i}.txt").write_bytes(f"item {i}\n".encode() * 13)
    git("add", ".")
    git("commit", "-qm", "Fixture")
    (folder / "pkg0" / "f2.txt").write_bytes(b"changed\n")
    return git("diff", "--binary")


def checkpoint(bh, folder, count):
    folder.mkdir()
    for i in range(5000):
        record = {"version": 1, "id": f"fixture-{i:05}", "time": "2026-01-01T00:00:00Z",
                  "base": "0" * 40, "tree": "1" * 40, "files": i, "status": "verified",
                  "quick": {"compile": {"key": "3" * 64, "at": "2026-01-01T00:00:00Z", "uses": 1}}}
        (folder / f"run-{i:05}.json").write_text(json.dumps(record))
    (folder / "latest.json").write_text(json.dumps(record))
    stats, result = sample([bh, "history", "--state", folder, "--limit", "1", "--json"], count)
    assert json.loads(result)["runs"][0]["files"] == 4999
    return stats


def flood(bh, repo, patch, mib):
    # Redirect the bounded report to disk so bench never blocks bh on a full pipe.
    code = """import os,sys
p = b'x' * 32768
for _ in range(int(sys.argv[1]) * 16):
    for stream in (sys.stdout.buffer, sys.stderr.buffer):
        stream.write(p)
"""
    command = [bh, "check", "--repo", repo, "--patch", patch, "--json", "--",
               sys.executable, "-c", code, str(mib)]
    peak = 0
    start = time.perf_counter()
    with tempfile.TemporaryFile() as out:
        with subprocess.Popen(command, stdout=out) as child:
            while child.poll() is None:
                if sys.platform.startswith("linux"):
                    try:
                        lines = Path(f"/proc/{child.pid}/status").read_text().splitlines()
                        for line in lines:
                            if line.startswith("VmHWM:"):
                                peak = max(peak, int(line.split()[1]))
                    except (FileNotFoundError, ProcessLookupError):
                        pass
                time.sleep(.002)
            assert child.returncode == 0
        out.seek(0)
        report = json.load(out)
    elapsed = time.perf_counter() - start
    assert report["status"] == "verified"
    candidate = report["checks"][0]["candidate"]
    digest = sha256()
    for _ in range(mib * 16):
        digest.update(b"x" * 32768)
    for label in ("stdout", "stderr"):
        data = candidate[label]
        assert data["bytes"] == mib * 512 * 1024 and data["truncated"]
        assert len(data["tail"]) == 8192 and data["sha256"] == digest.hexdigest()
    return {"total_mib": mib, "wall_ms": round(elapsed * 1000, 3),
            "controller_peak_rss_kib_linux": peak or None, "hashes_verified": True}


def keyboard(bh, repo, marker, count):
    import pty
    import select
    import termios

    master, slave = pty.openpty()
    saved = termios.tcgetattr(slave)
    code = """import os,sys,pathlib
pathlib.Path(sys.argv[1]).write_text("ready")
p = b'x' * 32768
while True:
    os.write(1, p)
    os.write(2, p)
"""
    proc = subprocess.Popen([bh, "watch", "--repo", repo, "--timeout", "20s", "--",
                             sys.executable, "-c", code, marker],
                            stdin=slave, stdout=slave, stderr=slave)

    def send_wait(key, expected):
        start = time.perf_counter()
        if key:
            os.write(master, key)
        received = b""
        while time.perf_counter() - start < 15:
            if select.select([master], [], [], .1)[0]:
                received += os.read(master, 4096)
                if expected in received:
                    return (time.perf_counter() - start) * 1000
        raise TimeoutError((key, expected, received[-500:]))

    try:
        send_wait(None, b"Checking")
        samples = []
        for _ in range(count):
            end = time.monotonic() + 15
            while not marker.exists() and time.monotonic() < end:
                time.sleep(.002)
            marker.unlink()
            time.sleep(.04)
            samples.append(send_wait(b"p", b"Paused."))
            send_wait(b"p", b"Resumed.")
        send_wait(b"q", b"Stopped.")
        assert proc.wait(timeout=5) == 0 and saved == termios.tcgetattr(slave)
        return summary(samples)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        os.close(master)
        os.close(slave)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--files", type=int, default=5000)
    parser.add_argument("--flood-mib", type=int, default=512)
    parser.add_argument("--skip-keyboard", action="store_true")
    args = parser.parse_args()
    if args.files < 3 or args.samples < 1 or args.flood_mib < 1:
        parser.error("need at least 3 files, 1 sample and 1 MiB")
    bh = args.binary.resolve()
    stats = {"platform": platform.platform(), "version": subprocess.check_output([bh, "version"], text=True).strip(),
             "git": subprocess.check_output(["git", "--version"], text=True).strip(),
             "sha256": sha256(bh.read_bytes()).hexdigest()}
    stats["help_process_to_exit"], _ = sample([bh, "--help"], args.samples)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stats["latest_of_5000_receipts"] = checkpoint(bh, root / "history", args.samples)
        repo = root / "small"
        patch = root / "example.diff"
        patch.write_bytes(fixture(repo, 8))
        stats["flood"] = flood(bh, repo, patch, args.flood_mib)
        if os.name == "posix" and not args.skip_keyboard:
            stats["pause_key_to_ack"] = keyboard(bh, repo, root / "busy", args.samples)
        large = root / "large"
        fixture(large, args.files)
        elapsed, result = sample([bh, "check", "--repo", large, "--json"], args.samples)
        report = json.loads(result)
        assert report["status"] == "checked" and len(report["changes"]) == 1
        stats["working_diff"] = dict(elapsed, files=args.files, tree=report["tree"])
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()

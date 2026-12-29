#!/usr/bin/env python3
"""Measure one and ten fresh bh processes on the same maximum-sized approved read.

Linux /proc PSS sampling deliberately runs outside bh. This is an instrumented
churn experiment. It cannot measure retention in a long-lived controller.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import select
import shutil
import subprocess
import tempfile
import time

from ci_check import decode
from measure import hardware, pressure, read
from report import require

SIZE = 512 * 1024
PATTERNS = ["a"*n for n in range(1, 9)]


def proc_kib(path, key):
    data = path.read_text()
    return int(next(line for line in data.splitlines() if line.startswith(key)).split()[1])


def sample(roots, binary):
    """Require all processes to have exec'd this image and still be alive."""
    try:
        if any(not (root/"exe").samefile(binary) for root in roots):
            return None
        pss = [proc_kib(root/"smaps_rollup", "Pss:") for root in roots]
        hwm = [proc_kib(root/"status", "VmHWM:") for root in roots]
        descriptors = [len(os.listdir(root/"fd")) for root in roots]
        if any(not (root/"exe").samefile(binary) for root in roots):
            return None
        return dict(estimated_group_pss_kib=sum(pss), largest_process_pss_kib=max(pss),
                    largest_process_hwm_kib=max(hwm), max_descriptors=max(descriptors))
    except (FileNotFoundError, ProcessLookupError, StopIteration):
        return None


def batch(binary, folder, width):
    cmd = [binary, "--json", "--state", "private", "ask", "--base", "source", "--path", "line.py", "--limit", "1"]
    for literal in PATTERNS:
        cmd += ["--query", literal]
    context = pressure()
    peaks, observations, unavailable = {}, 0, 0
    launch = time.monotonic_ns()
    with ExitStack() as resources:
        procs, roots, outputs, descriptors = [], [], [], {}
        waiter = select.poll()
        for _ in range(width):
            stream = resources.enter_context(tempfile.TemporaryFile(dir=folder))
            outputs.append(stream)
            child = resources.enter_context(subprocess.Popen(cmd, cwd=folder, stdout=stream,
                                                          stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL))
            procs.append(child)
            roots.append(Path("/proc")/str(child.pid))
            fd = os.pidfd_open(child.pid)
            resources.callback(os.close, fd)
            descriptors[fd] = child
            waiter.register(fd, select.POLLIN)
        started_us = (time.monotonic_ns() - launch) // 1000
        while descriptors:
            if len(descriptors) == width:
                try:
                    values = sample(roots, binary)
                except PermissionError:
                    # Linux can revoke /proc/PID/fd while a task exits. Count
                    # that interval as unavailable only if a tracked pidfd
                    # confirms the group ended. Preserve real access errors.
                    if not waiter.poll(50):
                        raise
                    values = None
                if values is None:
                    unavailable += 1
                else:
                    observations += 1
                    for key, value in values.items():
                        peaks[key] = max(value, peaks.get(key, 0))
            for fd, _ in waiter.poll(5):
                waiter.unregister(fd)
                proc = descriptors.pop(fd)
                require(proc.wait(timeout=2) == 0, "Read process failed")
            if (time.monotonic_ns() - launch) / 1e9 > 20:
                for p in procs:
                    if p.poll() is None:
                        p.terminate()
                raise RuntimeError("Read exceeded the lab deadline")
        elapsed_us = (time.monotonic_ns()-launch)//1000
        for stream in outputs:
            stream.seek(0)
            event = decode(stream.read(65537))[-1]
            require(event["status"] == "answered" and event["exit"] == 0 and "receipt" not in event,
                    "Unexpected search verdict")
            groups = event["result"]["results"]
            require(len(groups) == len(PATTERNS), "Lost search groups")
            for i, (group, pattern) in enumerate(zip(groups, PATTERNS)):
                require(group["query_index"] == i and group["matches"] == SIZE//len(pattern)
                        and group["truncated"] and len(group["hits"]) == 1, "Search coverage changed")
                hit = group["hits"][0]
                require((hit["offset"], hit["end"], hit["line"]) == (0, len(pattern), 1), "Wrong first hit")
    require(not (folder/"private").exists(), "Read created private state")
    return dict(width=width, elapsed_us=elapsed_us, launch_window_us=started_us, pressure=context,
                simultaneous_samples=observations, unavailable_samples=unavailable, **peaks)


def summarize(rows):
    def rank(arm, column, fraction):
        values = sorted(e[column] for e in arm if column in e)
        return values[math.ceil(len(values)*fraction)-1] if values else None
    result = {}
    for width in (1, 10):
        arm = [r for r in rows if r["width"] == width and r["round"] >= 0]
        complete = [r for r in arm if r["simultaneous_samples"] > 0]
        result[str(width)] = dict(batches=len(arm), sampled_batches=len(complete),
                                  pss_p50_kib=rank(arm, "estimated_group_pss_kib", .50),
                                  pss_p95_kib=rank(arm, "estimated_group_pss_kib", .95),
                                  pss_max_kib=rank(arm, "estimated_group_pss_kib", 1),
                                  largest_process_hwm_kib=rank(arm, "largest_process_hwm_kib", 1),
                                  max_descriptors=rank(arm, "max_descriptors", 1),
                                  batch_p50_us=rank(arm, "elapsed_us", .50),
                                  batch_p95_us=rank(arm, "elapsed_us", .95))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--rounds", type=int, default=100)
    args = p.parse_args()
    require(platform.system() == "Linux" and hasattr(os, "pidfd_open"), "Use Linux with pidfd support")
    require(1 <= args.rounds <= 500, "Choose 1 to 500 batches per width")
    identity = hashlib.sha256(args.binary.read_bytes()).hexdigest()
    seed = 20261220
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory(prefix="bh-memory-") as temp, args.out.open("x", encoding="utf-8") as log:
        folder = Path(temp)
        binary = folder/"bh"
        shutil.copyfile(args.binary, binary)
        binary.chmod(0o500)
        require(hashlib.sha256(binary.read_bytes()).hexdigest() == identity, "Binary changed")
        (folder/"source").mkdir()
        target = folder/"source/line.py"
        target.write_bytes(b"a"*SIZE)
        def emit(data):
            log.write(json.dumps(data, sort_keys=True, separators=(",", ":"))+"\n")
            log.flush()
        emit(dict(schema="bolt.memory/1", binary_sha256=identity, host=hardware(), rounds=args.rounds, warmups=1,
                  seed=seed, bytes=SIZE, patterns=PATTERNS, match_limit=1, sample_poll_ms=5,
                  pressure_events=read("/sys/fs/cgroup/memory.events"),
                  scope="fresh CLI processes only, summed PSS while all are alive, excludes parent and unrelated processes"))
        rows = []
        for i in range(-1, args.rounds):
            order = [1, 10]
            rng.shuffle(order)
            for width in order:
                row = batch(binary, folder, width)
                row.update(round=i)
                emit(row)
                rows.append(row)
        require(target.read_bytes() == b"a"*SIZE, "Source changed")
        summary = summarize(rows)
        require(all(value["sampled_batches"] > 0 for value in summary.values()), "No complete PSS samples")
        emit(dict(summary=summary, pressure_events=read("/sys/fs/cgroup/memory.events")))
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

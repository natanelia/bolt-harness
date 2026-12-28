#!/usr/bin/env python3
"""Attribute warm prompt residency to file sections of two known local Linux builds.

Read only the present bits of the executable mapping in our own temporary,
offline PTY children. Discard addresses and all timings in the result.
"""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
from unittest.mock import patch


HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_welcome10 as chat
from bench_typing10 import CONTROL_SHA256
from compare import require

PAGE = 4096
COPIES = 2
PAIRS = 4
PINS = dict(control=CONTROL_SHA256, trial="486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10")
FIELDS = ("Pss", "Pss_Anon", "Pss_File", "text", "data", "other")


def layout(blob):
    """Read ELF64 tables after checking the externally selected SHA-256 digest."""
    require(blob[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", blob, 16) == (2, 62),
            "Expected a static x86-64 executable")
    programs, sections = struct.unpack_from("<2Q", blob, 32)
    phsize, nprograms, shsize, nsections, names = struct.unpack_from("<5H", blob, 54)
    require(phsize == 56 and shsize == 64 and 0 < nprograms < 32 and 0 <= names < nsections < 256,
            "Unsupported ELF table")
    headers = [struct.unpack_from("<II6Q", blob, programs + i*phsize) for i in range(nprograms)]
    rx, = (row for row in headers if row[:2] == (1, 5))
    _, _, offset, address, _, size, memory, alignment = rx
    require(size == memory and alignment == PAGE and address % PAGE == offset % PAGE == 0
            and offset + size <= len(blob), "Unexpected executable layout")
    section = [struct.unpack_from("<II4QII2Q", blob, sections + i*shsize) for i in range(nsections)]
    start, length = section[names][4:6]
    strings = blob[start:start+length]
    ranges = {}
    for pos, _, flags, location, begin, count, *_ in section:
        if flags & 4 and count:
            name = strings[pos:strings.index(b"\0", pos)].decode("ascii")
            require(re.fullmatch(r"[.A-Za-z0-9_]{1,50}", name) and name not in ranges and
                    offset <= begin < begin+count <= offset+size and address+begin-offset == location,
                    "Executable outside the expected mapping")
            ranges[name] = [begin, begin+count]
    end = offset + size
    boundary = any(row[:2] == (1, 6) and row[2]//PAGE == (end-1)//PAGE for row in headers)
    return address // PAGE, dict(size=len(blob), start=offset, end=end, shared_last=boundary, sections=ranges)


def resident(child, start, count):
    require(child.poll() is None, "Probe lost its child")
    with Path("/proc", str(child.pid), "pagemap").open("rb", buffering=0) as stream:
        flags = os.pread(stream.fileno(), count*8, start*8)[7::8]
    require(len(flags) == count and child.poll() is None, "Page flags unavailable")
    return {i for i, flag in enumerate(flags) if flag & 128}


def intervals(pages):
    """Adjacent page intervals, half-open. Relative to the first executable file page."""
    groups = []
    for index in sorted(pages):
        if groups and index == groups[-1][-1]:
            groups[-1][-1] = index + 1
        else:
            groups.append([index, index+1])
    return groups


def pages(meta):
    return (meta["end"] - meta["start"] + PAGE - 1) // PAGE


def explain(meta, intervals_, text):
    selected = set()
    count = pages(meta)
    for left, right in intervals_:
        require(type(left) is type(right) is int and 0 <= left < right <= count, "Unbounded page run")
        selected.update(range(left, right))
    require(selected and intervals(selected) == intervals_, "Noncanonical page runs")
    shared = int(meta["shared_last"] and (count-1) in selected)
    require(type(text) is int and text == len(selected)*4 - shared*2, "PSS disagrees with present pages")
    tally = Counter()
    for index in selected:
        begin = meta["start"] + index*PAGE
        buckets = [k for k, (a, b) in meta["sections"].items() if begin < b and a < begin+PAGE]
        label = buckets[0] if len(buckets) == 1 else "boundary" if buckets else "padding"
        tally[label] += 4 - 2 * int(shared and index == count-1)
    return dict(tally)


def collect(paths, pins):
    require(os.uname().machine == "x86_64" and sys.platform == "linux" and
            os.sysconf("SC_PAGESIZE") == PAGE and sys.byteorder == "little" and
            "BOLT_MANAGED_POLICY" not in os.environ, "Use unmanaged Linux x86-64 with 4 KiB pages")
    raw = {}
    for arm, path in paths.items():
        with path.open("rb") as stream:
            data = stream.read(16*1024*1024+1)
        require(sha256(data).hexdigest() == pins[arm] and len(data) <= 16*1024*1024, "Unexpected binary")
        raw[arm] = data
    info = {k: layout(data) for k, data in raw.items()}
    original = chat._driver.snapshot
    observations = []

    def sample(child):
        arm = Path(child.args[0]).name.split("-")[0]
        start, metadata = info[arm]
        count = pages(metadata)
        first = resident(child, start, count)
        row = original(child)
        last = resident(child, start, count)
        require(first == last, "Page set changed while sampling")
        observations.append((arm, intervals(first)))
        return row

    with tempfile.TemporaryDirectory(prefix="bolt-resident-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        executables = {k: root / k for k in pins}
        for arm, path in executables.items():
            path.write_bytes(raw[arm])
            path.chmod(0o500)
        for reader in (chat._driver, chat._trial):
            stack.enter_context(patch.object(reader, "snapshot", sample))
        path = root / "probe.jsonl"
        chat.measure(executables, PAIRS, COPIES, root, path)
        records = chat.audit(path)
    history = iter(observations)
    rows = []
    for cycle, form, arm, copy in chat.order(PAIRS, COPIES):
        for stage in ("prompt", "preview"):
            exe, runs = next(history)
            require(exe == arm, "Unexpected executable sequence")
            if cycle:
                row = records[form, arm][cycle-1][stage]
                rows.append(dict(cycle=cycle, arm=arm, copy=copy, form=form, stage=stage, pages=runs,
                                 **{k: row[k] for k in FIELDS}))
    require(next(history, None) is None, "Extra page observations")
    return dict(schema="bolt.prompt-sections/1", binaries=pins, script=sha256(HERE.read_bytes()).hexdigest(),
                protocol=chat.PROTOCOL, kernel=os.uname().release, page_bytes=PAGE,
                layouts={k: data[1] for k, data in info.items()}, rows=rows)


def check_layout(meta):
    require(set(meta) == {"size", "start", "end", "shared_last", "sections"}
            and type(meta["size"]) is type(meta["start"]) is type(meta["end"]) is int
            and 0 <= meta["start"] < meta["end"] <= meta["size"] <= 16*1024*1024
            and meta["start"] % PAGE == 0 and type(meta["shared_last"]) is bool,
            "Invalid executable span")
    sections = meta["sections"]
    require(type(sections) is dict and 0 < len(sections) < 256, "Missing section map")
    last = meta["start"]
    for name, (begin, end) in sorted(sections.items(), key=lambda row: row[1]):
        require(type(begin) is type(end) is int and re.fullmatch(r"[.A-Za-z0-9_]{1,50}", name)
                and name not in ("boundary", "padding") and last <= begin < end <= meta["end"],
                "Invalid section placement")
        last = end


def audit(data, pins):
    require(data["schema"] == "bolt.prompt-sections/1" and data["binaries"] == pins
            and data["protocol"] == chat.PROTOCOL and data["script"] == sha256(HERE.read_bytes()).hexdigest()
            and data["page_bytes"] == PAGE, "Unexpected study identity")
    require(set(data["layouts"]) == set(pins), "Unexpected executable map")
    for meta in data["layouts"].values():
        check_layout(meta)
    require(len(data["rows"]) == PAIRS * len(chat.FORMS) * len(pins) * 2, "Wrong sample count")
    rows = iter(data["rows"])
    observed = {}
    for cycle, form, arm, copy in chat.order(PAIRS, COPIES):
        if not cycle:
            continue
        for stage in ("prompt", "preview"):
            item = next(rows)
            require(type(item["cycle"]) is type(item["copy"]) is int
                    and (item["cycle"], item["form"], item["arm"], item["copy"], item["stage"])
                    == (cycle, form, arm, copy, stage), "Missing observation")
            meta = data["layouts"][arm]
            result = explain(meta, item["pages"], item["text"])
            require(all(type(item[k]) is int and item[k] > 0 for k in FIELDS)
                    and item["Pss"] == item["Pss_Anon"] + item["Pss_File"]
                    and sum(result.values()) == item["text"]
                    and abs(item["text"] + item["data"] + item["other"] - item["Pss"]) <= 8,
                    "Invalid process sample")
            observed.setdefault(arm+"-"+stage, []).append(result)
    require(next(rows, None) is None, "Extra page sample")
    return {k: {name: sorted({d.get(name, 0) for d in values})
                for name in sorted(set().union(*(v.keys() for v in values)))} for k, values in observed.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--trial", type=Path)
    parser.add_argument("--variant-sha", help="Hash of a separately built layout trial")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = parser.parse_args()
    pins = dict(PINS)
    if args.variant_sha:
        require(re.fullmatch("[0-9a-f]{64}", args.variant_sha), "Expected a SHA-256 digest")
        pins["trial"] = args.variant_sha
    if args.out:
        require(args.control and args.trial, "Supply trusted release executables")
        record = collect(dict(control=args.control, trial=args.trial), pins)
        summary = audit(record, pins)
        with args.out.open("x") as stream:
            json.dump(record, stream, separators=(",", ":"), allow_nan=False)
            stream.write("\n")
    else:
        require(not args.control and not args.trial and args.audit.stat().st_size <= 512*1024,
                "Only a saved page record is needed for replay")
        summary = audit(json.loads(args.audit.read_bytes()), pins)
    print(json.dumps(summary, sort_keys=True))

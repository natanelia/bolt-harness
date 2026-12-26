#!/usr/bin/env python3
"""Locate the 44 KiB alpha.8 prompt increase using archived samples and ELF headers.

Default is static and launches nothing. --observe is an optional Linux-only
experiment on the two pinned executables inside the usual synthetic PTYs.
It records page counts only. The extra sampling invalidates wall timings.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "scripts"))
import bench_welcome as welcome
from compare import require

EXPECTED = dict(control="d12e78683e241dd3fddfec77b4e6a18f39e59f68c93c24e01d0997180823bcbf",
                trial="ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8")
PAGE, WINDOW = 4096, 65536


def artifact(path, arm):
    with path.open("rb") as stream:
        blob = stream.read(8_000_001)
    require(hashlib.sha256(blob).hexdigest() == EXPECTED[arm], "Expected the pinned " + arm + " Linux ELF")
    require(blob[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", blob, 16) == (2, 62),
            "Expected a static x86-64 executable")
    pos, = struct.unpack_from("<Q", blob, 32)
    size, count = struct.unpack_from("<HH", blob, 54)
    headers = [struct.unpack_from("<II6Q", blob, pos + i * size) for i in range(count)]
    rx, = (h for h in headers if h[:2] == (1, 5))
    _, _, offset, addr, _, length, memory, align = rx
    require(length == memory and align == PAGE and offset % PAGE == addr % PAGE == 0
            and (offset - addr) % WINDOW == 0, "Unexpected ELF load alignment")
    last = (offset + length - 1) // PAGE
    adjacent = any(h[:2] == (1, 6) and h[2] // PAGE == last for h in headers)
    require(adjacent, "Missing shared ELF boundary page")
    tail = last % (WINDOW // PAGE) + 1
    return blob, addr // PAGE, dict(bytes=len(blob), rx_offset=hex(offset), rx_length=length,
                                  rx_end=hex(offset + length), rx_pages=last + 1 - offset // PAGE,
                                  tail_pages=tail, tail_if_boundary_shared_kib=4 * tail - 2)


def archived():
    results = {}
    for name, stage in (("start", "prompt"), ("start", "preview"), ("preview", "preview")):
        path = ROOT / "evidence/alpha8/terminal" / (name + ".jsonl")
        with path.open("rb") as stream:
            meta = welcome.take(stream)
        require(meta["binaries"] == EXPECTED and meta["copies"] == 8 and meta["cycles"] == 100
                and meta["script"] == welcome.digest(Path(welcome.__file__)), "Wrong benchmark inputs")
        groups = welcome.audit(path, require_continuous=name == "preview")
        data = {}
        for key in ("text", "data", "Pss_File", "Pss_Anon", "Pss"):
            a, b = [[row[stage][key] for form in welcome.FORMS for row in groups[form, arm]]
                    for arm in EXPECTED]
            data[key] = dict(control=Counter(a), trial=Counter(b),
                             paired_delta=Counter(y - x for x, y in zip(a, b, strict=True)))
        results[name + "/" + stage] = data
    return results


def resident(child, first, count):
    # Only the RX file mapping of the private child started by this process.
    # Linux bit 63 is the present flag. Discard all other bits immediately.
    require(child.poll() is None, "Child exited before measurement")
    with (Path("/proc") / str(child.pid) / "pagemap").open("rb", buffering=0) as src:
        flags = tuple(bool(b & 128) for b in os.pread(src.fileno(), count * 8, first * 8)[7::8])
    require(len(flags) == count and any(flags) and child.poll() is None,
            "Page residency counters unavailable")
    return flags


def observe(inputs, heads):
    require(sys.platform == "linux" and os.uname().machine == "x86_64" and os.sysconf("SC_PAGESIZE") == PAGE
            and sys.byteorder == "little" and __debug__, "Use Linux x86-64 with 4 KiB pages and Python checks enabled")
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use a dedicated local fixture with no managed policy")
    rows = []
    snapshot = welcome.snapshot

    def capture(child):
        label = Path(child.args[0]).name
        arm = label.split("-")[0]
        stage = "preview" if len(rows) % 2 else "prompt"
        _, first, h = inputs[arm]
        count, tail = h["rx_pages"], h["tail_pages"]
        a = resident(child, first, count)
        item = snapshot(child)
        b = resident(child, first, count)
        rows.append(dict(arm=arm, copy=label, stage=stage, stable=a == b, text_kib=item["text"],
                         resident_tail=sum(b[-tail:]), resident_other=sum(b[:-tail]),
                         boundary_present=b[-1]))
        return item

    with tempfile.TemporaryDirectory(prefix="bolt-rx-") as tmp:
        root = Path(tmp).resolve()
        paths = {arm: root / arm for arm in inputs}
        for arm, exe in paths.items():
            exe.write_bytes(inputs[arm][0])
            exe.chmod(0o500)
        raw = root / "samples.jsonl"
        cycles, copies = 4, 2
        with patch.object(welcome, "snapshot", capture):
            welcome.measure(paths, cycles, copies, root, raw)
        samples = welcome.audit(raw)
        with raw.open("rb") as stream:
            require(welcome.take(stream)["binaries"] == EXPECTED, "Wrong copied executables")
        sequence = iter(rows)
        measured = []
        for cycle, form, arm, copy in welcome.order(cycles, copies):
            for stage in ("prompt", "preview"):
                row = next(sequence)
                require(row["stage"] == stage and row["copy"] == f"{arm}-{copy}", "Unexpected sample order")
                if cycle:
                    require(row["text_kib"] == samples[form, arm][cycle - 1][stage]["text"], "PSS sample mismatch")
                    fit = row["stable"] and row["boundary_present"] and row["resident_tail"] == heads[arm]["tail_pages"]
                    fit &= row["text_kib"] == 4 * (row["resident_tail"] + row["resident_other"]) - 2
                    measured.append(dict(**row, form=form, cycle=cycle, fits_tail_model=fit))
        require(next(sequence, None) is None, "Extra process sample")
    return measured


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("--observe", action="store_true", help="Opt in to new local paired PTY visits")
    args = parser.parse_args()
    inputs = {arm: artifact(getattr(args, arm), arm) for arm in EXPECTED}
    heads = {arm: h for arm, (_, _, h) in inputs.items()}
    result = dict(schema="bolt.prompt-residency/1", binaries=EXPECTED, elf=heads, archived_kib=archived())
    if args.observe:
        result["observed"] = observe(inputs, heads)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

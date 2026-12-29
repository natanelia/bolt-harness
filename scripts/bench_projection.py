#!/usr/bin/env python3
"""Pair the original prompt construction with NymCode's task-local fragments. No inference."""
import argparse
import hashlib
import json
import math
import os
import platform
from pathlib import Path
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def command(target, output, allocations, control=None):
    deps = [target / "deps", *sorted((target / "build").glob("*/*/out"))]
    args = ["rustc", "--edition=2024", "-O"]
    for name in ("serde", "serde_json"):
        libraries = [p for folder in deps for p in folder.glob(f"lib{name}-*.rlib")]
        if len(libraries) != 1:
            raise RuntimeError(f"Use a single-profile native release target with one locked {name} build.")
        args.extend(["--extern", f"{name}={libraries[0]}"])
    for folder in deps:
        if folder.is_dir():
            args.extend(["-L", f"dependency={folder}"])
    if allocations:
        args.extend(["--cfg", "measure_allocations"])
    source = ROOT / "scripts/bench_projection.rs"
    if control is not None:
        wrapper = output.parent / "paired.rs"
        wrapper.write_text(f'#[allow(dead_code)]\n#[path={json.dumps(str(control.resolve()))}] mod control;\n'
                           f'#[path={json.dumps(str(source))}] mod comparison;\nfn main() {{ comparison::main(); }}\n')
        args.extend(["--cfg", "control_codec"])
        source = wrapper
    return args + [str(source), "-o", str(output)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Matching NymCode build supplying the read-only schema")
    parser.add_argument("--release", type=Path, default=Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")) / "release")
    parser.add_argument("--control-source", type=Path, help="Compile this trusted prior projection.rs as the original arm")
    parser.add_argument("--pairs", type=int, default=100)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.pairs <= 10_000:
        parser.error("Choose 1 to 10,000 pairs.")
    binary = args.binary.resolve(strict=True)
    schema = subprocess.check_output([binary, "protocol", "--read-only"], timeout=10)
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    meta = dict(host=platform.platform(), rustc=subprocess.check_output(["rustc", "-V"], text=True).strip(),
                pairs=args.pairs, binary=digest(binary), schema=hashlib.sha256(schema).hexdigest(),
                benchmark=digest(ROOT / "scripts/bench_projection.rs"),
                implementation=digest(ROOT / "crates/nymcode-core/src/projection.rs"),
                scope="serialization only, all output compared byte for byte, complete synthetic history per sample")
    if args.control_source:
        meta["control"] = digest(args.control_source)
    with tempfile.TemporaryDirectory() as temp:
        timing, allocations = Path(temp) / "timing", Path(temp) / "allocations"
        for binary, tracked in [(timing, False), (allocations, True)]:
            subprocess.run(command(args.release, binary, tracked, args.control_source), check=True, timeout=180)

        def sample(exe, n):
            rows = subprocess.check_output([exe, str(n)], input=schema, timeout=300).splitlines()
            assert len(rows) == n * 8
            return [json.loads(line) for line in rows]

        data, memory = sample(timing, args.pairs), sample(allocations, 3)

    summary = {}
    for name in sorted({r["case"] for r in data}):
        summary[name] = {}
        for arm in ("original", "fragments"):
            match = lambda r: r["case"] == name and r["arm"] == arm
            elapsed = sorted(r["results"]["ns"] for r in data if match(r))
            measured = [r["results"] for r in memory if match(r)]
            assert len(elapsed) == args.pairs and len(measured) == 3
            assert measured[0] == measured[1] == measured[2]
            summary[name][arm] = dict(**measured[0], p50_us=statistics.median(elapsed) / 1000,
                                      p95_us=elapsed[math.ceil(.95 * len(elapsed)) - 1] / 1000)
        assert len({r["bytes"] for r in data + memory if r["case"] == name}) == 1
    with args.out.open("x") as out:
        json.dump(dict(meta=meta, summary=summary, timings=data, allocation_samples=memory), out, separators=(",", ":"))
        out.write("\n")
    for name, row in summary.items():
        print(name, *(f"{arm} {d['p50_us']:.2f}/{d['p95_us']:.2f} µs, {d['peak_bytes']} B peak" for arm, d in row.items()))


if __name__ == "__main__":
    main()

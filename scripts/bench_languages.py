#!/usr/bin/env python3
"""Compare one prevalidated ASCII classifier in Rust, GCC and Clang C++23."""
import argparse
import ctypes
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import statistics
import subprocess
import tempfile
import time

from compare import environment, require, sha

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "experiments/language"
PRODUCTION = ROOT / "crates/nymcode-core/src/disclosure.rs"
WIDE = PRODUCTION.with_suffix("") / "words_x86.rs"
SEED = 95071
MIB = 1 << 20
CONTROL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
WORD = re.compile(rb"[a-zA-Z0-9_+/-]+")
ARMS = ("rust", "gcc", "clang")


def command(args, directory):
    return subprocess.run(args, cwd=directory, capture_output=True, check=True,
                          text=True, timeout=90).stdout


def compile_cases(directory, profile, mode):
    # Extract the actual classifier. Omit the independent marker and page routines.
    source = PRODUCTION.read_text()
    core = source[source.index("const MIN_WORD:"):source.index("    /// The caller keeps")]
    checks = source[source.index("fn unsafe_unicode("):source.index("fn display_error(")]
    (directory / "classifier.rs").write_text(core + "}\n" + checks)
    # Keep feature detection and its portable fallback in the timed call.
    shutil.copyfile(WIDE, directory / WIDE.name)
    for name in ("words.cpp", "words.rs"):
        shutil.copyfile(EXP/name, directory/name)
    target = "x86-64" if profile == "baseline" else "native"
    cpp = ["-std=c++23", "-O3", "-fPIC", "-DNDEBUG", "-fno-rtti", "-fno-exceptions", "-c", "words.cpp", "-o"]
    options = {
        "rust": ["rustc", "--edition=2024", "-C", "opt-level=3", "-C", "panic=abort", "-C",
                 "target-cpu="+target, "-C", "codegen-units=1", "--crate-type", "cdylib",
                 "--emit=obj=rust.o,link=rust.so", "words.rs"],
        "gcc": ["g++", "-march="+target, *cpp, "gcc.o"],
        "clang": ["zig", "c++", "-target", "x86_64-linux-gnu", "-mcpu="+profile, *cpp, "clang.o"],
    }
    if mode == "avx2":
        for compiler in ["gcc", "clang"]:
            options[compiler].insert(-4, "-DAVX2_CLASSIFIER")
    if mode in ("tuned", "mask", "avx2"):
        options["gcc"].insert(-4, "-DMASK_DELIMITERS")
    if mode == "mask":
        options["clang"].insert(-4, "-DMASK_DELIMITERS")
    builds, callbacks = {}, {}
    for name, args in options.items():
        so = directory / (name + ".so")
        obj = directory / (name + ".o")
        command(args, directory)
        # A Rust object can refer to its bounds-check panic handler. Use the
        # Rust driver to supply its own runtime when linking the shared object.
        link = None
        if name != "rust":
            link = ["g++", "-shared", "-Wl,-z,defs", obj.name, "-o", so.name]
            command(link, directory)
        text = command(["size", "-A", obj.name], directory)
        size = sum(int(line.split()[1]) for line in text.splitlines() if line.startswith(".text"))
        builds[name] = dict(compile=args, link=link, artifact=sha(so), object_text_bytes=size)
        callback = ctypes.CDLL(str(so)).words
        callback.argtypes = (ctypes.c_char_p, ctypes.c_size_t)
        callback.restype = ctypes.c_int
        callbacks[name] = callback
    return builds, callbacks


def reference(data):
    require(data.isascii(), "Only prevalidated ASCII may enter this experiment")
    if CONTROL.search(data):
        return 1
    for match in WORD.finditer(data):
        if match.end() - match.start() < 20:
            continue
        word = match[0]
        if word.lower().startswith((b"sk-", b"akia", b"absk")):
            return 2
        if len(word) >= 44 and (len(re.findall(rb"[0-9]", word)) > 5 and
                                len(re.findall(rb"[a-zA-Z]", word)) > 7 and
                                re.search(rb"[^0-9a-fA-F]", word)):
            return 2
    return 0


def controls():
    yield b""
    for k in range(128):
        for lane in range(16):
            yield b" " * lane + bytes([k]) + b"z" * (49-lane)
    for size in range(1, 80):
        for prefix in (b"sK-", b"AkiA", b"absk", b"123456g", b"12345ab", b"123456a"):
            yield (prefix + b"b"*size)[:size]
    for mask in range(1 << 16):
        mid = bytes(32 if mask >> i & 1 else 65 for i in range(16))
        yield b" " + b"AKIA" + b"t"*11 + mid + b"A"*5 + b" " + b"M"*10
    # Force the run-time vector path on supported processors. Cover every
    # byte lane with the same short token and control boundaries.
    for lane in range(32):
        prefix = b" " * (96+lane)
        for k in range(128):
            yield prefix + b"ABSK" + b"X"*15 + bytes([k]) + b" " * 64
        for size in range(1, 93):
            for word in (b"AKIA"+b"T"*93, b"a1b2c3d4e5f6Gh9ji"*6, b"sk-"+b"m"*93, b"absk"+b"H"*93):
                yield prefix + word[:size] + b" " * 48
    rng = random.Random(SEED)
    for _ in range(1000):
        yield bytes(rng.choices(range(9, 128), k=rng.randrange(300)))


def validate(callbacks):
    count = 0
    for data in controls():
        expected = reference(data)
        for name, callback in callbacks.items():
            require(callback(data, len(data)) == expected, f"{name} disagrees with reference in control {count}")
        count += 1
    return count


def fixtures(mib):
    fragments = {
        "python": b"    total = price + delivery - voucher  # keep shipping\n",
        "typescript": b"export const total = (x: number) => x + 12.5; // quote\n",
        "identifier": b"a"*613 + b" \n",
        "boundaries": b"sk-" + b"W"*16 + b" " + b"12345" + b"x"*43 + b" __qvu/hi-wz++_ \t",
        "last_block": b"    return x+1; // item\n",
    }
    for case, line in fragments.items():
        n = mib*MIB + 7
        suffix = b" SK-" + b"T"*17 if case == "last_block" else b" \n"
        data = (line * (n // len(line)+1))[:n-len(suffix)] + suffix
        yield case, data, reference(data)


def summary(values):
    return dict(p50_ns=statistics.median(values), p95_ns=sorted(values)[(len(values)*95+99)//100 - 1])


def measure(callbacks, mib, samples):
    rng = random.Random(SEED)
    results = []
    for name, body, expected in fixtures(mib):
        require(expected == (2 if name == "last_block" else 0), "Unexpected generated workload")
        n = len(body)
        # A single immutable Python bytes buffer, inherited by all three calls.
        # Passing a c_char_p pointer and an explicit length preserves NULs.
        pointer = ctypes.c_char_p(body)
        for callback in callbacks.values():
            for _ in range(3):
                require(callback(pointer, n) == expected, "Warmup verdict differs")
        orders = list(permutations(ARMS)) * (samples // 6)
        rng.shuffle(orders)
        rows = []
        for order in orders:
            row = dict(order=list(order))
            for engine in order:
                call = callbacks[engine]
                start = time.perf_counter_ns()
                observed = call(pointer, n)
                elapsed = time.perf_counter_ns() - start
                require(observed == expected, "Timed verdict differs")
                row[engine] = elapsed
            rows.append(row)
        numbers = {engine:summary([r[engine] for r in rows]) for engine in ARMS}
        print(name, "p50 / p95 (ms)", *(f"{a} {v['p50_ns']/1e6:.3f}/{v['p95_ns']/1e6:.3f}"
                                          for a,v in numbers.items()), flush=True)
        results.append(dict(case=name, size=n, expected=expected, workload=hashlib.sha256(body).hexdigest(),
                            observations=rows, timings=numbers))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=102, help="multiple of 6 for complete order balance")
    parser.add_argument("--mib", type=int, default=4)
    parser.add_argument("--profile", choices=("baseline", "native"), default="baseline")
    parser.add_argument("--cpp", choices=("avx2", "tuned", "mask", "literal"), default="avx2")
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    require(platform.system()=="Linux" and platform.machine()=="x86_64", "This test targets Linux x86-64")
    require(6 <= args.samples <= 1200 and args.samples % 6 == 0 and 1 <= args.mib <= 32, "Invalid sample size")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="nymcode-words-") as temp:
        directory = Path(temp)
        versions = {prog:command([prog, "--version"], directory).splitlines()[0]
                    for prog in ("g++", "rustc")}
        versions["zig"] = command(["zig", "version"], directory).strip()
        versions["clang"] = command(["zig", "c++", "--version"], directory).splitlines()[0]
        versions["rust_verbose"] = command(["rustc", "-vV"], directory).strip()
        builds, callbacks = compile_cases(directory, args.profile, args.cpp)
        count = validate(callbacks)
        print(f"{count} independently checked inputs per implementation", flush=True)
        if args.cpu is not None:
            require(args.cpu in os.sched_getaffinity(0), "Selected CPU unavailable")
            os.sched_setaffinity(0, {args.cpu})
        before = environment()
        observed = measure(callbacks, args.mib, args.samples)
        after = environment()
    record = dict(schema="bolt.word-classifier/1", seed=SEED, platform=platform.platform(), profile=args.profile, cpp=args.cpp,
                  affinity=sorted(os.sched_getaffinity(0)), cpu=next(line.split(":",1)[1].strip() for line in
                  Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),
                  builds=builds, versions=versions, source=sha(PRODUCTION), driver=sha(Path(__file__)),
                  sources={p.name:sha(p) for p in [EXP/"words.rs", EXP/"words.cpp", WIDE]},
                  warmups=3, controls=count, samples=args.samples, before=before, after=after, results=observed)
    with args.out.open("x") as output:
        json.dump(record, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.stderr[-2000:]) from error

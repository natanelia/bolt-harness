#!/usr/bin/env python3
"""Parse and verify a locally built LLVM module with rustc's matching Linux LLVM."""
import argparse
import ctypes as c
import functools
import hashlib
import json
from pathlib import Path
import subprocess

PTR = c.c_void_p
OUT = c.POINTER(PTR)


@functools.cache
def llvm():
    """Use the compiler distribution, never a library supplied by the project."""
    sysroot = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip())
    version = subprocess.check_output(["rustc", "-vV"], text=True).strip()
    shared, = (sysroot/"lib").glob("libLLVM.so.*-rust-*")
    lib = c.CDLL(str(shared.resolve(strict=True)))
    for symbol, restype, args in (
        ("LLVMGetVersion", None, [c.POINTER(c.c_uint)] * 3),
        ("LLVMContextCreate", PTR, []),
        ("LLVMContextDispose", None, [PTR]),
        ("LLVMCreateMemoryBufferWithContentsOfFile", c.c_int, [c.c_char_p, OUT, OUT]),
        ("LLVMParseIRInContext", c.c_int, [PTR, PTR, OUT, OUT]),
        ("LLVMVerifyModule", c.c_int, [PTR, c.c_int, OUT]),
        ("LLVMDisposeMessage", None, [PTR]),
        ("LLVMGetTarget", c.c_char_p, [PTR]),
        ("LLVMGetFirstFunction", PTR, [PTR]),
        ("LLVMGetNextFunction", PTR, [PTR]),
        ("LLVMIsDeclaration", c.c_int, [PTR]),
        ("LLVMDisposeModule", None, [PTR]),
    ):
        fn = getattr(lib, symbol)
        fn.restype, fn.argtypes = restype, args
    v = [c.c_uint() for _ in range(3)]
    lib.LLVMGetVersion(*(c.byref(a) for a in v))
    release = ".".join(str(a.value) for a in v)
    if "LLVM version: " + release not in version.splitlines():
        raise RuntimeError("Rust and LLVM versions differ")
    return lib, version, release


def verify(path, *, dependency=False):
    lib, compiler, release = llvm()
    context, buf, module, msg = lib.LLVMContextCreate(), PTR(), PTR(), PTR()

    def check(code):
        if code:
            raise ValueError(c.string_at(msg).decode(errors="replace") if msg else "LLVM error")

    try:
        check(lib.LLVMCreateMemoryBufferWithContentsOfFile(bytes(path), c.byref(buf), c.byref(msg)))
        # LLVMParseIRInContext takes ownership of the buffer on both outcomes.
        check(lib.LLVMParseIRInContext(context, buf, c.byref(module), c.byref(msg)))
        check(lib.LLVMVerifyModule(module, 2, c.byref(msg)))  # LLVMReturnStatusAction
        triple = lib.LLVMGetTarget(module).decode("ascii")
        counts = [0, 0]
        fn = lib.LLVMGetFirstFunction(module)
        while fn:
            counts[int(bool(lib.LLVMIsDeclaration(fn)))] += 1
            fn = lib.LLVMGetNextFunction(fn)
        if not triple or not (counts[0] or dependency):
            raise ValueError("Expected a target and at least one function definition")
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        return dict(file=path.name, bytes=path.stat().st_size, sha256=sha, target=triple,
                    definitions=counts[0], declarations=counts[1], rustc=compiler.splitlines()[0],
                    llvm=release, verifier="LLVMVerifyModule", verified=True)
    finally:
        if msg:
            lib.LLVMDisposeMessage(msg)
        if module:
            lib.LLVMDisposeModule(module)
        lib.LLVMContextDispose(context)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.module), sort_keys=True, indent=2))

# Bolt alpha.9 platform evidence

The release builder used the checkpoint profile at `f0a380a82617eeab424891ad8f1c5b3bd48b0e97`. Each executable and its LLVM modules came from one Cargo invocation. The [input archive](../INPUTS.md) retains all 140 staged files and the smoke test. The source ZIP also includes later scripts, evidence and documentation.

| Platform | Executable bytes | LLVM modules | Build seconds | Checks run |
| --- | ---: | ---: | ---: | --- |
| Linux x86-64 | 7,538,528 | 98 | 285.0 | [Native](linux-x86_64.txt) |
| Linux ARM64 | 6,398,176 | 97 | 313.4 | [QEMU](linux-arm64.txt) |
| macOS Apple Silicon | 6,355,568 | 95 | 270.7 | Mach-O metadata and ad hoc code page checks |
| macOS Intel | 7,221,728 | 96 | 320.0 | Mach-O metadata |
| Windows x64 | 7,201,280 | 101 | 259.7 | [Wine](windows-x86_64.txt) |
| Windows ARM64 | 5,955,584 | 102 | 319.7 | [Wine under emulation](windows-arm64.txt) |

[Build intervals](builds.jsonl) are individual observations on a shared Linux x86-64 machine with a four-CPU allocation. The six sequential optimized builds emitted LLVM IR and reused host build tools within this capture. Each target compiled in its own workspace. These times exclude later packaging, verification and smoke tests. Use the [contributor guide](../../../docs/BUILD.md) for incremental builds.

The two macOS slices form one 13,597,296-byte universal executable for macOS 13 and later. Its SHA-256 is `133e2f54e5941a1207e795920e8afacca9db4a2546a17b77030529213fa7ad8f`. The packages are unsigned developer builds with no Apple notarization. No Mac or native Windows run has been recorded. ARM Linux ran under emulation.

The separate [Windows x64](../offline/mcp-windows-x86_64.json) and [Windows ARM64](../offline/mcp-windows-arm64.json) exercises check the offline MCP profile preview and four client refusals per build. Bolt’s MCP server uses standard I/O. Its client requires an approved socket pair on a supported Unix host. No live external service participated.

The six targets contain 589 verified LLVM modules. The companion `Bolt-5.0.0-alpha.9-all-llvm-ir.zip` has SHA-256 `ad344218e1f61ec1f2d60d63132b2350596a37779a9cfa3e99ad7a2f27294b67`. See [LLVM inspection](../../../docs/LLVM.md) to navigate the controller and core function indexes.

## Recheck the delivered bytes

Run `python3 -EsB scripts/check_alpha9.py` in the extracted package to check the saved identities, smoke tests, extension previews, grouped queries and cancellation records offline.

Run from a source package on Linux x86-64 with Python 3.11 or later. Put Rust 1.100.1 on `PATH` with its matching LLVM 23.1.5 shared library in the Rust sysroot. Keep the two original ZIP names and save the combined `Bolt-5.0.0-alpha.9-SHA256SUMS` beside them as `SHA256SUMS`. Separate directories also work if each has its own `SHA256SUMS` file. Pass the actual download paths.

```sh
python3 -EsB scripts/verify_release.py \
  /path/to/Bolt-5.0.0-alpha.9-preview-all.zip \
  /path/to/Bolt-5.0.0-alpha.9-all-llvm-ir.zip \
  --out alpha9-verification.json
```

This recomputes hashes and checks the binaries and matching LLVM archives without executing them. Use [native validation](../../../docs/NATIVE_VALIDATION.md) to exercise a build on its intended host.

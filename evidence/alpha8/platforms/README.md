# Platform evidence

The controller sources are pinned at `0fe0e4bb0a255ea404045e65f1c5cfbbcdad477c`. Each executable and LLVM capture came from the same Cargo invocation with the checkpoint feature. The source distribution can contain later documentation, audits and observations. Run `python3 -EsB scripts/audit_platforms8.py` to check the release inputs and records offline. The [source archive](../INPUTS.md) preserves all 139 staged files and the smoke test at the original revision.

| Target | Binary bytes | LLVM modules | Execution evidence |
| --- | ---: | ---: | --- |
| Linux x86-64 | 7,524,384 | 98 | [Native](linux-x86_64.txt) |
| Linux ARM64 | 6,386,784 | 97 | [Emulation](linux-arm64.txt) |
| macOS Apple Silicon | 6,339,120 | 95 | Mach-O metadata and ad hoc page checks |
| macOS Intel | 7,209,480 | 96 | Mach-O metadata |
| Windows x64 | 7,187,968 | 101 | [Wine](windows-x86_64.txt) |
| Windows ARM64 | 5,939,200 | 102 | [Wine under emulation](windows-arm64.txt) |

The two macOS slices form one 13,580,848-byte universal executable with a deployment floor of macOS 13. These developer downloads lack publisher signatures and notarization. The [manifest](builds.jsonl) includes the separate target times and SHA-256 values. Review the [host coverage and failed environment setup](../guest/README.md) before treating a target as ready.

The companion `Bolt-5.0.0-alpha.8-all-llvm-ir.zip` contains 589 modules and both controller and shared-crate function indexes. Its SHA-256 is `4dc23da6c4c9888ee097c3f38407c8d5aa670be9ab86a2bd50046fa331abce88`. See [LLVM inspection](../../../docs/LLVM.md) to compare a paired release archive and inspect a named function. The IR describes the compiler output before the final native link.

## Recheck the delivered bytes

Run from a source package on Linux x86-64 with Python 3.11 or later. Put Rust 1.100.1 on `PATH` with its matching LLVM 23.1.5 shared library in the Rust sysroot. Keep the two original ZIP names and save the combined `Bolt-5.0.0-alpha.8-SHA256SUMS` beside them as `SHA256SUMS`. Separate directories also work if each has its own `SHA256SUMS` file. Pass the actual download paths.

```sh
python3 -EsB scripts/verify_release.py \
  /path/to/Bolt-5.0.0-alpha.8-preview-all.zip \
  /path/to/Bolt-5.0.0-alpha.8-all-llvm-ir.zip \
  --out alpha8-verification.json
```

This recomputes hashes and checks the binaries and matching LLVM archives without executing them. Use [native validation](../../../docs/NATIVE_VALIDATION.md) to exercise a build on its intended host.

# App downloads and first run

28 December 2026 · [Controller](../platforms/README.md) `364f5ec` · Source package `97571bd` · [App checksums](SHA256SUMS) · [Complete review](gate-replay.json) · [LLVM readback](readback.json)

The portable app includes Bolt, a getting started guide, example projects, integrations, notices and offline checks. The full developer package also has Rust sources and the test and build tools. The Linux guest is a separate download. **These are unsigned preview builds.**

| Platform | Portable bytes | Developer package bytes | Validation here |
| --- | ---: | ---: | --- |
| Linux x86-64 | 4,206,338 | 24,587,971 | Native terminal and app installs |
| Linux arm64 | 3,925,501 | 24,307,942 | Emulated controller smoke test |
| macOS universal | 7,607,550 | 27,986,937 | Structural checks on both slices |
| Windows x86-64 | 4,535,882 | 27,313,666 | Controller smoke test under Wine |
| Windows arm64 | 4,258,483 | 27,030,587 | Compatibility smoke test |

All five app archives matched the corresponding developer packages. The [full check](gate-replay.json) covers the 16 selected input and evidence groups, all eight developer downloads and the [589 LLVM modules](../../../docs/LLVM.md). A digest identifies the bytes under review. It does not establish the publisher's identity, signing, operating system compatibility or quality on real projects.

## What happened after installation

Two [clean installs](app-install.json) of the 286-file Linux x86-64 app produced identical reports. Each used an empty home, a read-only package, no network and a temporary project. Bolt opened the editor, restored the terminal on exit and ran the bundled offline checks. No account was used.

In the included checkout example we started in `shop`, chose **Sandboxed** and searched a sibling folder for the voucher test. Bolt found the test at line 7. A local preview showed only lines 7–9. The same request was blocked under Read only and after closing and restarting the terminal. The listener received no model connection.

## Check your copy

Use a trusted source checkout containing these post-package records. The first command reads only the records and reports zero opened downloads. The second opens all five portable archives and eight developer packages and compares the IR archive to the recorded LLVM verifier result. Neither executes the downloaded files. Use `--apps DIR` for portable archives outside the default `apps` directory.

```sh
python3 -EsB scripts/check_downloads11.py
python3 -EsB scripts/check_downloads11.py --dist dist/alpha11 \
  --llvm dist/alpha11/ir/Bolt-5.0.0-alpha.11-all-llvm-ir.zip
```

The following commands **run the app**. Use a trusted download and verify the SHA-256 separately first. Repeating the original installation check requires Linux x86-64, Bubblewrap, Python 3.11+ and the same kernel profile. The [release procedure](../../../docs/RELEASE11_CHECKS.md) covers a fresh LLVM verification.

```sh
set -eu
dir=$(mktemp -d)
python3 -EsB scripts/check_app_install.py --distribution dist/alpha11 \
  --app dist/alpha11/apps/Bolt-5.0.0-alpha.11-preview-app-linux-x86_64.tar.gz \
  --sha256 118227b6f8fc3fe2fc6e8189ac5fa474d97a3eb5de68d9834b8e934d191155d2 \
  > "$dir/install.json"
python3 -EsB scripts/check_downloads11.py --installed "$dir/install.json"
```

[Local CPU launcher and model checks](local/README.md) · [Timing and memory](../RESULTS.md) · [Open release requirements](../../../docs/STATUS.md)

# Portable apps and installation evidence

28 December 2026 · [Build](../platforms/README.md) `d893691` · Packaged source `32e1586` · [Portable checksums](SHA256SUMS) · [Release check](gate-replay.json) · [LLVM readback](readback.json)

The portable download contains the same executable as its full developer package, together with a starter guide, examples, integrations, licenses and offline checks. The developer package also contains the Rust source, evidence and build tools. The Linux guest is a separate download. All previews are unsigned.

| Download | Portable bytes | Developer package bytes | App installation exercised here |
| --- | ---: | ---: | --- |
| Linux x86-64 | 4,148,668 | 21,346,642 | Yes |
| Linux arm64 | 3,871,588 | 21,059,103 | No |
| macOS universal | 7,523,299 | 24,720,819 | No |
| Windows x86-64 | 4,474,534 | 23,754,074 | No |
| Windows arm64 | 4,197,724 | 23,472,494 | No |

## What happened in a clean home

[Two identical installation reports](app-install.json) came from separate unpackings of the Linux x86-64 app. One used staging and the other used the retained distribution. Each ran the 276-file app read-only inside a fresh offline namespace with no account, checkout, Codex CLI or existing Bolt state.

1. At the signed-out prompt the documented first read showed the voucher calculation. Help opened, the terminal exited cleanly and the prior terminal settings returned.
2. Inside `examples/checkout/shop` the tester chose Sandboxed, then opened `../tests/test_checkout.py`. Read only denied the identical path. The tester chose Sandboxed again and exited. A new session denied that path. The local model listener received zero connections.
3. The installed suite passed 18 host checks, six voucher cases, the Code Mode review and an MCP citation. A real interrupt returned 130. Recovery restored zero grants and replayed zero effects.

These launches exercised no live inference, provider billing, translation or guest execution. [Separate guest trials](../runtime/README.md) cover other behavior. A Linux installation cannot establish portability or publisher identity.

## Repeat the checks

Use a trusted checkout containing this post-package evidence. The first command checks the recorded selection and reports **zero** archives examined. The second checks all five portable archives against the full source, five platform packages, combined archive and guest. It also binds the exact LLVM ZIP to an earlier successful LLVM 23.1.5 readback of 589 modules over six targets. Neither command executes a downloaded program.

```sh
python3 -EsB scripts/check_downloads10.py
python3 -EsB scripts/check_downloads10.py --dist dist/alpha10 \
  --llvm dist/alpha10/ir/Bolt-5.0.0-alpha.10-all-llvm-ir.zip
```

The app files and their own `SHA256SUMS` are under `dist/alpha10/apps`. Supply `--apps DIR` when stored separately. The recorded [22 checks](gate-replay.json) include the compiled capture and comparisons against packaged executables. The standalone binary option and later paced soak were omitted at packaging. [Release checks](../../../docs/RELEASE10_CHECKS.md) explains how to repeat individual observations.

For the same Linux kernel, Python 3.11+ and Bubblewrap setup, the following command **runs** a trusted download. Check its digest against an independently reviewed copy first. Save the report in a fresh directory.

```sh
dir=$(mktemp -d)
python3 -EsB scripts/check_app_install.py --distribution dist/alpha10 \
  --app dist/alpha10/apps/Bolt-5.0.0-alpha.10-preview-app-linux-x86_64.tar.gz \
  --sha256 291f83f69c2d5ba7f02a08bb43bdcaf7faac68e5c8feda4f2bcb1e0a100ddc06 \
  > "$dir/install.json" &&
python3 -EsB scripts/check_downloads10.py --installed "$dir/install.json"
```

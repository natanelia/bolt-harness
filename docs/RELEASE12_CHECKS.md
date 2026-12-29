# Check Bolt 5.0.0-alpha.12

> **Legacy release guide.** These instructions use the original Bolt downloads and commands. To install NymCode, follow the [source build and migration guide](BASH_INSTALL.md).

Use a trusted checkout or the source archive on Linux x86-64 with Python 3.11 or later. The [release reader](../scripts/check_release12.py) verifies saved records offline. A passing result covers only the groups listed under `checked`. Review `not_checked` before relying on it. The download is unsigned.

## 1. Check the controller

```sh
LAB=evidence/alpha12
python3 -EsB scripts/check_release12.py --records "$LAB"
```

The input archive identifies controller `b0ab6b8f61b6f36d5d3a991e1d5082d38a8b77da`. The [matrix](../evidence/alpha12/platforms/README.md) binds six executables, six IR inventories and four smoke reports to those bytes. The packaging commit may be newer because the measurements and documentation follow the build. Use `--binary /path/to/bh --require binary` to compare the native Linux x86-64 executable.

## 2. Check downloads and the paired LLVM readback

Keep the development archives with their own checksum list in `DIST`. The compact apps and their separate checksums belong under `apps/`. Confirm hashes through a trusted channel before running programs. See the [installation guide](NATIVE_VALIDATION.md) and [LLVM toolchain](LLVM.md).

```sh
DIST=/absolute/path/to/distribution
LLVM=/absolute/path/to/Bolt-5.0.0-alpha.12-all-llvm-ir.zip
READBACK=/absolute/path/to/new-readback.json
python3 -EsB scripts/verify_release.py \
  "$DIST/Bolt-5.0.0-alpha.12-preview-all.zip" "$LLVM" --out "$READBACK"
python3 -EsB scripts/check_release12.py \
  --dist "$DIST" --apps "$DIST/apps" --llvm "$LLVM" --readback "$READBACK" \
  --require dist --require apps --require llvm
```

The first command reads the modules, uses LLVM to verify them and rebuilds the function indexes. The second command checks the pair and all shipped bytes without invoking any packaged executable.

## 3. Bind current observations

Run the following with the previous variables, an unpacked build capture and the exact Linux binary. The capture directory is a build artifact. If you have only the source package, omit the first two lines of options and replace `--require all` with the particular groups you need.

```sh
python3 -EsB scripts/check_release12.py \
  --binary "$BH" --capture "$CAPTURE" \
  --dist "$DIST" --apps "$DIST/apps" --llvm "$LLVM" --readback "$READBACK" \
  --runtime "$LAB/runtime" --upgrade "$LAB/upgrade/report.json" \
  --witness "$LAB" --checkout "$LAB" --prefix "$LAB/prefix" \
  --interactive "$LAB/interactive" --stress "$LAB/interactive" \
  --local "$LAB/local/launch.jsonl" --cli "$LAB/cli" --files --require all
```

| Group | What it tests |
| --- | --- |
| `runtime` | [Sandboxed](../evidence/alpha12/runtime/README.md), script imports, access revocation, picker disclosure, session navigation |
| `upgrade` | [Reopening histories](../evidence/alpha12/upgrade/README.md), exports, stale inputs and rollback |
| `witness` | [Deleting a lane](../evidence/alpha12/lanes/README.md), stale patch refusal, offline guest and add-on checks |
| `checkout` | [Two voucher patches](../evidence/alpha12/pricing/README.md) graded against the same expanded contract |
| `prefix` | [Permission changes and prompt reuse](../evidence/alpha12/prefix/README.md) with a local model |
| `interactive` and `stress` | [Startup and recovery](../evidence/alpha12/interactive/clocks.md), typing, residency, churn, output pressure and required evidence loss |
| `local` | Direct and deferred local startup, including interpreter and helper memory |
| `cli` and `files` | Offline client timings, task outcomes, full file searches and excerpts with pinned controls |

The [previous release](RELEASE11_CHECKS.md) has its own reader. The [production criteria](PRD.md#11-release-criteria-and-build-order) require additional host, account, reliability, signing and field evidence.

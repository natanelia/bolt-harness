# Check Bolt 5.0.0-alpha.11

> **Legacy release guide.** These instructions use the original Bolt downloads and commands. To install NymCode, follow the [source build and migration guide](BASH_INSTALL.md).

Use a trusted copy of this source on Linux x86-64 with Python 3.11 or later. The [release reader](../scripts/check_release11.py) checks recorded evidence without executing Bolt, the packaged code, a model or a guest. Read the JSON fields `checked` and `not_checked` before relying on any result. A content hash can detect changed bytes. It cannot authenticate a publisher.

## 1. Check the controller

From the root of the source package or repository, run

```sh
LAB=evidence/alpha11
python3 -EsB scripts/check_release11.py --records "$LAB"
```

The reader binds [175 archived inputs](../evidence/alpha11/inputs.json.gz) to the Rust controller revision `364f5ec401263086ffbff57a90781f0faee23d41`. It checks the ordered build log, six LLVM manifests, executable metadata, checker identity, guest pin and four smoke transcripts. It compares the source with the active checkout when that checkout still declares alpha.11.

Use `--binary "$BH" --require binary` to compare the specific Linux x86-64 executable. For a build audit, `--capture "$CAPTURE" --require capture` checks the [combined capture](BUILD.md#reproduce-the-cross-build) created by `package_ir.py`. That capture has the staged source and the six executables in the release order. The raw matrix is in build order.

## 2. Check downloads and the paired LLVM readback

Use a trusted `SHA256SUMS` for each set of files. The [platform guide](NATIVE_VALIDATION.md) covers extraction and [clean installation checks](BUILD.md#compact-app-downloads). The compact app, full developer distribution and IR ZIP are separate. For an offline readback of an entire release, set the following paths.

```sh
DIST=/absolute/path/to/distribution
LLVM=/absolute/path/to/ir/Bolt-5.0.0-alpha.11-all-llvm-ir.zip
READBACK=/absolute/path/to/new-readback.json

python3 -EsB scripts/verify_release.py \
  "$DIST/Bolt-5.0.0-alpha.11-preview-all.zip" "$LLVM" --out "$READBACK"
python3 -EsB scripts/check_release11.py \
  --dist "$DIST" --apps "$DIST/apps" --llvm "$LLVM" --readback "$READBACK" \
  --require dist --require apps --require llvm
```

The first command needs the matching [Rust and LLVM tools](LLVM.md). It runs the LLVM verifier and independently rebuilds the function indexes. The second command validates the paired readback, full archive contents and compact apps. Keep all five developer packages, the combined ZIP, source ZIP, pinned guest archive and their adjacent checksum file together. Checking a downloaded guest archive does not install it.

## 3. Bind current observations

The controls use the same executable and comparison protocols as the [predeclared study](../evidence/alpha11/STUDY.md). Run the offline checks from a full source tree.

```sh
LAB=evidence/alpha11
python3 -EsB scripts/check_release11.py --records "$LAB" \
  --runtime "$LAB/runtime" --upgrade "$LAB/upgrade/report.json" \
  --witness "$LAB" --checkout "$LAB" --cli "$LAB/cli" --files \
  --prefix "$LAB/prefix" --local "$LAB/local/launch.jsonl" \
  --interactive "$LAB/interactive" --stress "$LAB/interactive"
```

| Input | What the reader checks |
| --- | --- |
| `--runtime` | [Linux sandbox](../evidence/alpha11/runtime/README.md), session replay, permissions, missing guest, activity while searching, private draft scope and the output of nine offline scripts |
| `--upgrade` | [History upgrade](../evidence/alpha11/upgrade/README.md), rollback controls and exports in a disposable test |
| `--witness` | Guest readiness, stale links, preserved map and [granted and denied add-ons](../evidence/alpha11/offline/agent-addons.json). Supply the whole alpha.11 directory. |
| `--checkout` | [Voucher repair](../evidence/alpha11/pricing/README.md), independent recheck, plausible wrong patch and the two distinguishing cases. Supply the whole alpha.11 directory. |
| `--cli` and `--files` | Pinned binaries and tools, complete observations, scripted reads and edits, checked locations and excerpts. Both use the same release folder. |
| `--local` | All 100 [local prompt pairs](../scripts/bench_local_chat.py), the direct and deferred launcher identities, measured CPU set and memory of the terminal and peer. No inference runs. |
| `--prefix` | [Permission changes and local token reuse](../evidence/alpha11/prefix/README.md), including the first call after `/forget`. No hosted cache is measured. |
| `--interactive` | Separate first-prompt and continuous launch-to-evidence clocks, 100 pairs for each launch form |
| `--stress` | Typing, retained memory, ten concurrent terminals, active editing under pressure, simultaneous output on two pipes, session listing, checkpoint validation and history audit |

Supply the observation arguments, `--binary`, `--capture` and all four packaging arguments together with `--require all` to require every group. This also checks the selected evidence against the archives. Use `--expect HEX` when you have an independent digest for that exact selection of inputs.

## 4. Check the finished packages

The [app reports](../evidence/alpha11/downloads/README.md) and [optional CPU launcher reports](../evidence/alpha11/downloads/local/README.md) came after packaging. Use a trusted checkout containing those reports to compare the exact download bytes and see which installation paths were exercised. The hashes are also available without opening or running the archives.

**Scope.** These are preview checks. The [production gates](PRD.md#11-release-criteria-and-build-order) include real account, hardware, long-run, field and signing evidence. The reader never treats an offline replay as production approval. See [the previous release](RELEASE10_CHECKS.md) for the alpha.10 procedure.

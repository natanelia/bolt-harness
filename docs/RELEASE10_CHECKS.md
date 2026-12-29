# Alpha.10 release checks

> **Legacy release guide.** These instructions use the original Bolt downloads and commands. To install NymCode, follow the [source build and migration guide](BASH_INSTALL.md).

Use [check_release10.py](../scripts/check_release10.py) to check the unsigned `5.0.0-alpha.10` checkpoint preview from a trusted matching source tree on Linux with Python 3.11 or later. The verifier works offline. It never starts Bolt, an archived script, a model, a guest or LLVM. It reads archives in place and writes the result to standard output.

**Exit 0 means the selected inputs agree.** Missing or invalid required evidence withholds the report. Supply `--json` for a structured record with the checks performed, omitted inputs, investigation thresholds and open production gates. `production_ready` stays false. Use `--expect SHA256` to repeat the same selection against a separately reviewed `evidence_sha256`. A local digest detects changes. It cannot authenticate a publisher.

## 1. Check the build and platform records

Set `RECORDS` to the directory containing the capture. It defaults to `evidence/alpha10`. The build revision identifies the compiled sources. Packaging can use a later source revision that adds evidence.

```sh
RECORDS=evidence/alpha10
python3 -EsB scripts/check_release10.py --records "$RECORDS"
python3 -EsB scripts/check_release10.py --records "$RECORDS" \
  --capture "$CAPTURE" --require inputs capture
```

- `platforms/builds.jsonl` must contain the checkpoint header followed by the six successful [build targets](../scripts/package.py) in package order. `ir/` holds one `TARGET.json` module manifest for each target.
- `platforms/` also holds the four `TARGET.txt` smoke transcripts. Linux x86-64 has native smoke coverage. Linux arm64 and both Windows targets have compatibility coverage. The two macOS slices have build records only. A local Apple ad hoc code directory does not establish publisher signing.
- `inputs.json.gz` stores the compiled revision under `controller` and the corresponding UTF-8 files under `source`. Include the Cargo manifests and lockfile, `build.rs`, `src/`, `crates/`, `guest/`, `examples/`, `tests/fixtures/lanes/` and `scripts/smoke.sh`. The verifier checks this archive when present. Use `--inputs FILE` for a separate copy.
- `--capture DIR` checks the combined [package_ir.py](../scripts/package_ir.py) capture, its staged source and all six executables. `--binary FILE` checks just a separate Linux x86-64 executable. `--build FILE` checks a distribution's `BUILD.json`, discovered automatically in an extracted source package. Metadata alone cannot verify executable bytes.

## 2. Check downloads and the paired LLVM readback

For the compact apps use the [download and installation replay](../evidence/alpha10/downloads/README.md). It checks five portable packages against this exact distribution and can compare a fresh Linux installation with the original observation.

Set `DIST` to [package.py](../scripts/package.py)'s checkpoint output. Keep its `SHA256SUMS`, source ZIP, five platform downloads and combined ZIP together. The guest tarball is required when declared in `BUILD.json`. Each sibling must carry identical common files. The verifier compares each executable with its metadata and links the two universal macOS slices to the thin build records.

```sh
python3 -EsB scripts/check_release10.py --records "$RECORDS" --dist "$DIST"
```

For a fresh [LLVM verification](LLVM.md), use the matching Rust toolchain. Set `LLVM` to the all-target IR ZIP with its own adjacent `SHA256SUMS` entry and `READBACK` to a fresh report path. Only the first command below invokes the existing LLVM verifier. If the report already exists, run the second command alone.

```sh
python3 -EsB scripts/verify_release.py \
  "$DIST/Bolt-5.0.0-alpha.10-preview-all.zip" "$LLVM" --out "$READBACK"
python3 -EsB scripts/check_release10.py --records "$RECORDS" --dist "$DIST" \
  --llvm "$LLVM" --readback "$READBACK" --require inputs dist guest llvm --json
```

Replay checks both ZIP digests, member inventories, module sizes, manifests, target counts, first-party index counts and the exact prior verification report. It does not rerun LLVM or validate program behavior. Endpoint markers in an executable cannot establish live account access.

## 3. Bind current observations

Provide only the recordings to check. Each must identify this Linux executable. The earlier terminal series from the same alpha version cannot substitute for fresh measurements. The commands below show one possible layout. Keep external observations separate or under `RECORDS` at their intended package paths. When a supplied record also exists at that path in the package the bytes must agree.

```sh
python3 -EsB scripts/check_release10.py --records "$RECORDS" --dist "$DIST" \
  --llvm "$LLVM" --readback "$READBACK" \
  --upgrade "$RUN/upgrade.json" --host "$RUN/host.json" --cli "$RECORDS/cli" \
  --typing "$RUN/typing.json" --residency "$RUN/residency.jsonl" \
  --churn "$RUN/churn.jsonl" --welcome "$RUN/welcome.jsonl" \
  --continuous "$RUN/continuous.jsonl" --flood "$RUN/flood.jsonl" \
  --sandbox "$RECORDS/runtime/sandbox.json" --absence "$RECORDS/runtime/absence.json" \
  --permissions "$RECORDS/runtime/permissions.json" --recovery "$RUN/recovery.json" --checkout "$RECORDS" --witness "$RECORDS" --prefix "$RECORDS/prefix" \
  --require inputs dist guest llvm upgrade host cli typing residency churn welcome continuous flood sandbox absence permissions recovery checkout witness prefix --json
```

| Flag | Recording to supply |
| --- | --- |
| `--upgrade` | [Alpha.8 upgrade and disposable rollback](UPGRADE10.md) captured with `--builds "$RECORDS/platforms/builds.jsonl"`. A development trial is ineligible. |
| `--host` | [check_host.py](../scripts/check_host.py) Linux x86-64 checklist from the same kernel and controller as the native smoke log. |
| `--cli` | The complete 100-round [scripted CLI study](../scripts/revision3_cli.py). Keep only the plan, receipt and five JSON Lines series here. Use [cli10_report.py](../scripts/cli10_report.py) for the detailed timing table. |
| `--prefix` | [One-token CPU replay](../evidence/alpha10/prefix/README.md) across 16 permission transitions. Require the preflight and both passes, including the cold `/forget` boundary. A hit is an observation, never a requirement. |
| `--witness` | [Scripted repair, external diff and guest probe](../evidence/alpha10/lanes/README.md), two wrong changes, stale revision and independent add-on controls. Include the sibling build records. |
| `--checkout` | A directory with the [agent repair, model-free check and additional grades](../evidence/alpha10/pricing/README.md). Require both peer byte totals, the original 4/4 results and the distinct 16/18 and 18/18 regrades. |
| `--recovery` | [Session recovery](RECOVERY10.md) with 10,000 sessions and a separate 5,000-turn history. Require all 100 samples per endpoint, intact content, the 13 refusal controls and the time to reach an editable prompt. |
| `--permissions` | One connected [walk through all 16 permission transitions](../formal/check_permissions_runtime.py), plus a revoked reference, a late reply and an interrupted command. The provider is scripted and cache hits remain unknown. |
| `--absence` | [Denied run](../scripts/check_sandbox_absence.py) in a disposable Linux namespace with Python available and the guest absent. Requires an editable prompt and a working local view after the denial. |
| `--sandbox` | [Cross-folder conversation](../scripts/check_sandbox.py) with `"$BH" --guest`. Require both the Python draft and follow-up, a real TypeScript error, two fresh JavaScript runs and an unchanged original after exporting the private diff. Driver, binary, guest image and checker must match. |
| `--typing` | [bench_typing10.py](../scripts/bench_typing10.py) with the pinned alpha.9 control and at least 100 pairs for all three default geometries. |
| `--residency` | [bench_terminal_residency.py](../scripts/bench_terminal_residency.py) with `run "$BH" --profile release --cycles 100`. Includes an independently changed final excerpt and cleanup. |
| `--flood` | [Chat under terminal pressure](FLOOD_CHAT.md) version 2. Require 100 complete 500 MiB trials with raw editor echoes, cited answers, blocked writes and cancellation. Warnings remain visible in the release report. |
| `--churn` | [bench_churn.py](../scripts/bench_churn.py) bursts with one and ten terminals. Use `--mib 4 --sessions 10 --pages 3 --cycles 100`. |
| `--soak` | A separate completed ten-terminal run with a positive `--interval-ms`. The report separates actual duration from planned coverage. A short paced run provides no 48-hour qualification. |
| `--welcome`, `--continuous` | [bench_welcome10.py](../scripts/bench_welcome10.py) paired alpha.9 and alpha.10 recordings with at least 100 cycles. Capture once with the default clock and separately with `--continuous`. |

The offline studies do not establish model quality, paid entitlement, a cache hit rate, or a live performance lead. Native Apple Silicon, other native profiles, release trust, recovery under pressure, two weeks of use, fresh matched tasks and follow-up remain separate [production gates](PRD.md#11-release-criteria-and-build-order).

Run the verifier's isolated tests with `python3 -EsB -m unittest discover -s scripts -p test_check_release10.py`. They use small synthetic archives, inert non-Linux slice fixtures and recorded or synthetic control data. No test starts a packaged program.

### Earlier releases

To reproduce the earlier release reports from the repository root on Linux, run `python3 -EsB scripts/check_alpha7.py`, `python3 -EsB scripts/check_alpha8.py` and `python3 -EsB scripts/check_release9.py`. Add `--require-soak` only with that release's separate paced trace. The optional traces are absent from this source distribution.

A recorded run identifies the scripts used at capture time. The [offline readers](../scripts/recorded_drivers.py) bind the older digests from `0b25a57` separately from the reviewed files used to read each changed format. They check the original rows and checksums in place and never run source from the recordings. Changing a reader requires a new compatibility review. A fresh capture uses its own actual scripts. Replaying saved rows cannot certify the current executable or establish who produced the rows.

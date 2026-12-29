# Downloads and first run

Unsigned preview · 29 December 2026 · [Controller](../platforms/README.md) `b0ab6b8` · Packaged source `07ecee4`

[App checksums](SHA256SUMS) · [Linux installation](app-install.json) · [Companion for a local model](local/README.md) · [Full release checks](gate-replay.json) · [LLVM verification](readback.json)

Each app contains the terminal, starter examples, integration files, notices and offline checks. The developer package includes source and tools. The Linux test guest is a separate download.

| Platform | App bytes | Developer package bytes | Validation here |
| --- | ---: | ---: | --- |
| Linux x86-64 | 4,236,437 | 26,886,162 | Native terminal and app installs |
| Linux ARM64 | 3,950,418 | 26,595,763 | QEMU |
| macOS Universal | 7,659,795 | 30,308,465 | Binary inspection only |
| Windows x64 | 4,562,839 | 29,754,073 | Wine |
| Windows ARM64 | 4,284,008 | 29,469,108 | Wine and ARM emulation |

## Installation checks

Two independent installs of the 286-file Linux x86-64 app produced identical reports. Each opened in an empty home with a read-only installation and networking disabled. The terminal restored its input settings after exit. In the sample checkout, the user selected Sandboxed. Tab showed names in `../tests/` and filled in the chosen name without sending the prompt. Local search found the voucher test and `/view` returned lines 7 through 9. Switching to Read only hid the filename and blocked reading the sibling. A restart also blocked that read. No connection reached the model.

[All 16 evidence groups](../../../docs/RELEASE12_CHECKS.md) were checked, including five app archives and the six LLVM module sets. This is an unsigned preview. File digests protect against accidental changes. They cannot authenticate the publisher or establish native behavior on untested systems.

## Check your copy

Use a separately trusted checkout containing the post-package records. The first command reads the records only. The second reads the archives without running the programs. The original source package predates its own download receipts.

```sh
python3 -EsB scripts/check_downloads12.py
python3 -EsB scripts/check_downloads12.py --dist dist/alpha12 \
  --llvm dist/alpha12/ir/Bolt-5.0.0-alpha.12-all-llvm-ir.zip \
  --local dist/alpha12/local/Bolt-Local-0.3.0-alpha.12-linux-x86_64.tar.gz
```

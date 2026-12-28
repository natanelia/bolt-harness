# Bolt 5.0.0-alpha.10 · Platform evidence

[Build records](builds.jsonl) · [Module manifests](../ir/) · [Native validation guide](../../../docs/NATIVE_VALIDATION.md) · [Recheck the release](../../../docs/RELEASE10_CHECKS.md)

This is an unsigned preview. Rust 1.100.1, LLVM 23.1.5 and Zig 0.14.1 produced six executables from controller `d893691cdd8aa414b46f7cd577969747e1479185` on 28 December 2026. The [input archive](../inputs.json.gz) binds the working source to that revision. It is data for comparison only. The checker fingerprint is `a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d`.

| Platform | What ran | Bytes | Executable SHA-256 |
| --- | --- | ---: | --- |
| [linux-x86_64](linux-x86_64.txt) | Native on Linux 6.18.64 | 8,771,808 | `486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10` |
| [linux-arm64](linux-arm64.txt) | QEMU compatibility check | 7,371,200 | `eb793dddf588d516add158d5d65812f725aa5e157a6789eb51bc2755407b65ba` |
| macos-arm64 | Cross-build and Mach-O metadata only | 7,347,776 | `14dbf9c4f502bdedf2b198d185de8951d2a522128783ff793ac6b62bafc93ade` |
| macos-x86_64 | Cross-build and Mach-O metadata only | 8,358,160 | `4d234ea8424cd198bde803bc648ff0f1d535b402436138ef8511bd14211cfded` |
| [windows-x86_64](windows-x86_64.txt) | Wine compatibility check | 8,366,080 | `89274ae873b1dc963dc238c92a4ac00f4451d2c36ba91ef4ea677a046a0aef5f` |
| [windows-arm64](windows-arm64.txt) | Wine under ARM emulation | 6,902,272 | `29dda3e336a34b3500b2ec871d7b612738ab4e0f488caddf38c2d5f6c5e49fae` |

The Linux x86-64 [host run](../offline/host.json) covered 18 local checks, including wrong edits, independent rechecks, exports, and stale review and export refusals. The terminal and offline guest paths have [separate results](../runtime/README.md). The compatibility transcripts establish a subset of command behavior. They cannot establish native console, sign-in, key storage, performance or isolation on those operating systems. The macOS slices are packaged together and still need physical Mac testing and publisher notarization.

## Compatibility with working state

The Linux [upgrade and rollback](../offline/upgrade.json) exercised 78 command outcomes and four exports with a disposable alpha.8 checkout and prior journals. Six previously verified claims in each direction became stale. The test restored zero grants and repeated zero external effects. The original journals and the committed, staged, working and untracked files stayed unchanged. This covers the [tested private history format](../../../docs/UPGRADE10.md) only.

## Replay

Run from the source root on Linux with Python 3.11 or later. These commands inspect the saved identities and reports. They do not launch an agent.

```sh
python3 -EsB scripts/check_release10.py \
  --upgrade evidence/alpha10/offline/upgrade.json \
  --host evidence/alpha10/offline/host.json \
  --require inputs host upgrade
```

With the matching executable available, add `--binary /path/to/bh` and include `binary` in `--require`. The [LLVM instructions](../../../docs/LLVM.md) cover the larger companion archive and the all-platform executable ZIP. A locally computed checksum can detect damage but cannot authenticate the publisher.

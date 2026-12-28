# Bolt 5.0.0-alpha.11 · Platform evidence

[Build records](builds.jsonl) · [Module manifests](../ir/) · [Native validation guide](../../../docs/NATIVE_VALIDATION.md)

This is an unsigned preview. Rust 1.100.1, LLVM 23.1.5 and Zig 0.14.1 produced six executables from controller `364f5ec401263086ffbff57a90781f0faee23d41` on 28 December 2026. The [input archive](../inputs.json.gz) binds the working source to that revision. It is data for comparison only. The checker fingerprint is `d98f180155e1066037d6936868c8273292ca8ef498d73921c395cdc4b1969568`.

| Target | Coverage | Bytes | Executable SHA-256 |
| --- | --- | ---: | --- |
| [linux-x86_64](linux-x86_64.txt) | Native Linux 6.18.64 | 8,829,376 | `4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe` |
| [linux-arm64](linux-arm64.txt) | QEMU user emulation | 7,410,848 | `5df5fd345f6e7f6c65910f56066aca7f8a9a3bf2889269ca4c36d7fbc1cc2a92` |
| macos-arm64 | Cross-build and Mach-O metadata | 7,380,800 | `41c4657c4a7bedf9a5d6b8ba38520169dffc454426b40d7f44ce40a00aa5ca5f` |
| macos-x86_64 | Cross-build and Mach-O metadata | 8,411,416 | `acfbe2c0b5d3d4211f82635b86c38ce5739d0f7e92eb97428eef2a173d9b061d` |
| [windows-x86_64](windows-x86_64.txt) | Wine compatibility check | 8,423,936 | `36b797f7c57c08dedb50a0655d614aa860915d9f5e9584e128c1f06270e980fc` |
| [windows-arm64](windows-arm64.txt) | Wine under ARM emulation | 6,946,816 | `dd64aa6d437a7fb46a3451cf3275419224e5bf9f47afde4e588235ca68ca668e` |

Only Linux x86-64 ran natively. The [permission, guest and session tests](../runtime/README.md) and [upgrade trial](../upgrade/README.md) used that exact executable. Compatibility runs cover a subset of commands. They cannot establish native terminal behavior, account access, storage protection, resource use or isolation. Neither Mac slice ran here. Code signing, independent reproduction, native installation and notarization remain open.

Run `python3 -EsB scripts/check_release11.py` from the source root to replay the manifests. Supply `--binary /path/to/bh --require binary` to compare a local Linux x86-64 executable. The [LLVM guide](../../../docs/LLVM.md) describes the companion archive. A matching digest checks content and cannot establish the publisher’s identity.

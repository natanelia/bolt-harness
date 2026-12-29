# Bolt 5.0.0-alpha.12 · Platform evidence

[Build log](builds.jsonl) · [Module manifests](../ir/) · [Native validation guide](../../../docs/NATIVE_VALIDATION.md)

Rust 1.100.1 and Zig 0.14.1 built this unsigned preview from controller `b0ab6b8f61b6f36d5d3a991e1d5082d38a8b77da`. The [source archive](../inputs.json.gz) pins the input bytes. The independent checker fingerprint is `04e166a53086c063e0d1cfac1970809de739d717b3ca67ebf1b8bf098245da31`.

| Target | Coverage | Bytes | Executable SHA-256 |
| --- | --- | ---: | --- |
| [linux-x86_64](linux-x86_64.txt) | Native Linux 6.18.64 | 8,883,392 | `e56e8fb49107254e050e156acaf050557b72605fad692c7d255b8e1ef2ecf0f4` |
| [linux-arm64](linux-arm64.txt) | QEMU user emulation | 7,447,664 | `8f92483c05228bfb1962126c0494154d34115845a63ee5e20e80f3c86c229b1e` |
| macos-arm64 | Cross-build and Mach-O inspection | 7,430,640 | `fa5a04a24b3dde8014281b4dcc4b74fdc007f1a7a3b436b9b5f30ad45984addc` |
| macos-x86_64 | Cross-build and Mach-O inspection | 8,460,864 | `a2f5edb21de7623df0c7c1ad8863032a6d6727e9c2ddce4c5478665409200c41` |
| [windows-x86_64](windows-x86_64.txt) | Wine | 8,477,696 | `7c52e2953f64c52eb2bc41eb00781e5ee53a8bfd493e5f2d2940ed7e7b5fbe26` |
| [windows-arm64](windows-arm64.txt) | Wine under ARM emulation | 6,989,824 | `c063b037f712b25ec7de72f697a3b5a1c0a2a9ae71dc5d8583d1b41b01e07d6a` |

Linux x86-64 is the only native result. Each runnable profile records the executable, smoke script and exercised commands. Apple hardware, native Windows, WSL2 and Linux on ARM hardware still need validation. Only the Linux x86-64 sandbox has guest evidence here.

The six-target LLVM IR archive is 171,739,446 bytes. SHA-256 is `43af1d748ebdb62f6aadb8ebe1671232a9d36f3b6f8fd853019f9d186561f855`. Run `python3 -EsB scripts/check_release12.py` to replay the records. For a packaged release use `--dist DIR --llvm ZIP --readback REPORT --require llvm` with the matching [LLVM readback](../../../docs/LLVM.md). A digest identifies content. It cannot authenticate its publisher.

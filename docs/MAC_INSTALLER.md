# Install Bolt on macOS

> **Legacy release guide.** These instructions use the original Bolt downloads and commands. To install NymCode, follow the [source build and migration guide](BASH_INSTALL.md).

The next Mac build adds [optional updates from chat](MAC_UPDATES.md). The alpha.14 download still needs manual installation.

The [alpha.14 preview](../README.md) includes a universal command for Apple Silicon and Intel Macs running macOS 13 or later. The `.pkg` opens in Apple Installer. The `.tar.gz` is the portable download for anyone who wants to keep the executable in a separate folder.

**This preview is unsigned and unnotarized.** macOS may block it. If it does, stop and leave the security settings intact. The checksum detects changed bytes, but cannot establish publisher identity by itself.

1. Download `Bolt-5.0.0-alpha.14-macos-universal.pkg` from the macOS installer link. In Terminal, run `shasum -a 256 ~/Downloads/Bolt-5.0.0-alpha.14-macos-universal.pkg`. Compare the result with the installer entry in the site’s `SHA256SUMS` before opening the file.
2. Open the package and choose the startup disk. Installer requests administrator approval for the shared command. It installs `/usr/local/bin/bh` and third-party notices under `/usr/local/share/bolt-harness-5.0.0-alpha.14/`.
3. Open a new Terminal window and run `/usr/local/bin/bh --version`. Expect `5.0.0-alpha.14`. In your project directory, run `bh`. Use `/usr/local/bin/bh` directly if your shell finds a different command or omits `/usr/local/bin` from its search path.

The preinstall script stops if the command or notices directory already exists, including a broken link. It rejects symbolic links in the installation paths. If there is a conflict, keep the existing command and use the [portable download](NATIVE_VALIDATION.md#verify-and-unpack). The package leaves shell profiles and credentials alone. Installation requires no provider access.

## How the package was checked

The Linux build host read back the XAR, both cpio archives and all Bill of Materials entries. The executable is the same universal binary in the [recorded compact download](../evidence/alpha14/downloads/gate-replay.json). Tests cover a clean destination, existing commands, links, notice collisions, permissions, checksum changes and the complete released package. These are static checks and temporary-directory shell tests. Native Installer behavior, OS trust checks and startup still need validation on both Mac architectures.

## Offline rebuild

Use the frozen alpha.14 Mac tarball in `dist/alpha14/apps`. Run in a private working directory from the repository root. The reference toolchain uses Linux x86-64, CPython 3.12.14 with zlib 1.3.2, GNU `cksum`, `bsdtar` 3.7.4, and two [bomutils](https://github.com/hogliux/bomutils) commands. Use `mkbom` at commit `c247002e2f49878bab32dd0fcf805810ae0992cb` for timestamp support and `lsbom` from tag `0.2` (commit `3f7dc2dbbc36ca1c957ec629970026f45594a52c`) for the independent readback. The latter builds with `make CXXFLAGS=-std=c++11 build/bin/lsbom`. Keep the selected executables on the build host's `PATH`. Nothing is downloaded by the builder.

```sh
python3 -ISB scripts/mac_installer.py --out dist/alpha14/installer
python3 -ISB scripts/mac_installer.py --verify dist/alpha14/installer
python3 -ISB -m unittest discover -s scripts -p test_mac_installer.py -v
```

The first command requires a new output folder. The second reconstructs the package and compares every byte. The full readback test requires both downloads and the packaging tools.

# Install Bolt from Terminal

On macOS 13+ or Linux, use Bash, curl and the system archive and checksum tools. The installer selects a universal Mac binary or a Linux x86-64 or ARM64 build. These previews are unsigned. Apple notarization is pending. If macOS blocks launch, keep security settings enabled.

```bash
curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash
```

Run `~/.local/bin/bh` from a project. If another installation takes priority, use the full path. Optionally add `export PATH="$HOME/.local/bin:$PATH"` to your shell profile. Bolt does not change it. Open `/login` for ChatGPT or Amazon Bedrock. The optional Linux execution guest is separate.

## Inspect before installing

The one-liner executes the current script from GitHub. To review exactly what runs, download it into a new directory, read it, then run the saved file.

```bash
curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh -o install.sh
less install.sh
bash install.sh --verify
bash install.sh
```

The script checks the archive before extraction and the executable before installation. Both SHA-256 values are embedded in the script. This protects against a mismatched download. You still trust the script's publisher. The verification option leaves no installed application.

## Updates and removal

Run the original one-liner again to follow the current installer. It switches the link at `~/.local/bin/bh` only after staging a validated version under `~/.local/share/bolt/`. It refuses to replace an unrelated command, a modified binary or a newer version. Previous versions stay on disk. The signed Mac package update channel is separate.

To uninstall, inspect `readlink ~/.local/bin/bh`. If it points into the Bolt installation directory, remove that link and the version directories you no longer need. Project files, settings and credentials are separate.

## Release record

The [alpha.16 archives](https://github.com/natanelia/bolt-harness/tree/52772b36a2b926e60910f57a508d62ba28f84f61) correspond to source revision `5c96f5d0a849f63d86fd602c994a0d5696cff6cc`. See the [checksums and Linux smoke tests](../evidence/alpha16/). Linux x86-64 ran natively and ARM64 ran under emulation. Both Mac slices passed static format and source checks. Native Mac installation still needs validation.

To regenerate this installer, supply the reviewed Mac kit and release binaries in the Cargo target tree for both Linux musl targets. Choose a new output directory.

```bash
python3 -B scripts/package_bash.py --kit Bolt-5.0.0-alpha.16-mac-signing.zip \
  --target target --out bash-release \
  --origin https://raw.githubusercontent.com/natanelia/bolt-harness/52772b36a2b926e60910f57a508d62ba28f84f61
cmp bash-release/install.sh install.sh
(cd bash-release && sha256sum -c ../evidence/alpha16/SHA256SUMS)
(cd scripts && python3 -B -m unittest test_package_bash)
```

Omit `--origin` to stage a single offline `bolt.sh` containing all three archives.

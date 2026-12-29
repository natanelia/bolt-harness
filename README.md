## Install Bolt from Terminal

For macOS 13+ (Apple Silicon and Intel) and Linux (x86-64 and ARM64).

```bash
curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash
```

The main-branch installer follows the latest published installer revision. This branch stores only the three pinned archives and checksums. See the source and installer on main. It selects your platform and verifies SHA-256 before installing in your user account. Run `~/.local/bin/bh` in your project. Run the installer again to update. Existing unrelated commands and shell profiles stay untouched.

This is an unsigned preview. Apple signing and notarization are pending. Keep system security settings enabled if macOS blocks launch. The separate signed-package update channel is not used by Bash installs. The optional Linux test guest is separate.

# Mac updates for Bolt

The website still distributes alpha.14. It cannot update itself. The first signed, update-capable package needs a one-time installation. Its preflight accepts the exact alpha.14 command with a matching Installer receipt, or an earlier signed Bolt from the same Apple team. It refuses unrelated commands, symlinks, version collisions and downgrades. Keep macOS security settings enabled.

## In chat

Use the signed installation at `/usr/local/bin/bh`. Private updates need GitHub CLI at `/opt/homebrew/bin/gh` or `/usr/local/bin/gh`, signed in to github.com with read access to `natanelia/bolt-harness`. A model sign-in gives no GitHub access. Bolt clears inherited tokens and project settings when starting the helper. Use the normal GitHub CLI login in your home directory.

| Command | What happens |
| --- | --- |
| `/update` | Check the private repository for a newer Mac package. |
| `/update on` | Check now and enable background checks at chat startup. Successful results are cached for 24 hours. |
| `/update install` | Download the offered version and ask macOS for administrator approval. Restart Bolt when ready. |
| `/update off` | Disable future automatic checks and dismiss this offer. A request in progress may finish. |

Automatic checks start disabled. Offers appear between turns so the editor keeps your draft. An automatic check sends a release lookup to GitHub without any prompt or project files. The updater is unavailable in managed, bare and no-history chats. The current process stays on the old version until restarted. If installation is interrupted, verify the installed version before trying again.

## Signing a release

The signing ZIP is for the publisher. Only use a trusted copy with a separately verified SHA-256. It contains both slices of the executable and the release scripts. No signing keys are included.

1. On a Mac with current Xcode command line tools and an active Apple Developer Program membership, install the **Developer ID Application** and **Developer ID Installer** identities with their private keys in the login Keychain. Use one valid identity of each kind for the same team.
2. Save the notarization account locally with `xcrun notarytool store-credentials BoltNotary`. Complete Apple's prompts in Terminal. Keep credentials, private keys and app-specific passwords out of chat and source control.
3. Extract the ZIP, open Terminal in the extracted folder and run `bash sign.command YOURTEAMID`. Replace YOURTEAMID with your ten-character Apple team ID. To use another Keychain profile, pass its name as the second argument.
4. The script checks the kit, signs the universal executable with hardened runtime and a timestamp, signs the component package, submits it to Apple, waits for acceptance, staples and validates the ticket, then checks Gatekeeper. It only copies the final installer into the current directory after all checks pass.
5. Test a clean installation and an upgrade on both Apple Silicon and Intel with Gatekeeper enabled. Check a declined approval and the next launch. Inspect the resulting package checksum and test the command before release.

The signing script never publishes. For private updates, publish the resulting stapled package as an asset of a **non-draft** release in the private repository. For example, tag `v5.0.0-alpha.15` takes `Bolt-5.0.0-alpha.15-macos-universal.pkg`. The client selects the highest numbered 5.0.0 alpha with a matching asset among the latest 100 releases. The privileged helper checks the Developer ID Installer team, Gatekeeper verdict, package identifier and exact version on a private copy before calling Apple Installer. Website delivery has its own package checks and requires a separate release.

## Preparing the signing ZIP from source

Use the reviewed build checkout, Rust targets and Zig toolchain described in docs/BUILD.md. Set ZIG_DIR to the Zig installation and CARGO_TARGET_DIR to a new build directory. On the release builder run

```sh
export MACOSX_DEPLOYMENT_TARGET=13.0
unset BOLT_TRUSTED_GUEST
cargo-zigbuild build --offline --locked --features checkpoint --release \
  --target aarch64-apple-darwin --target x86_64-apple-darwin
python3 -B scripts/prepare_mac_signing.py --target "$CARGO_TARGET_DIR" \
  --zig "$ZIG_DIR" --out Bolt-mac-signing.zip
```

The builder checks the source fingerprint and architecture of both slices. A fingerprint detects stale build inputs. It does not authenticate the publisher.

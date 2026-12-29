# Private Mac updates

## Set up your Mac once

The website still offers Bolt alpha.14. These steps require a newly built NymCode signing kit. The old Bolt kit does not install NymCode. You need an active Apple Developer Program membership to sign and notarize for distribution. If someone else signs the release for you, install their verified package directly and skip the publisher steps.

1. Install current Xcode, open it once and sign in under Settings → Accounts. Select your team and open Manage Certificates. Create a **Developer ID Application** and a **Developer ID Installer** certificate. Both private keys must be in your login Keychain. Your team’s Account Holder may need to create these identities.
2. In Terminal, run `xcrun notarytool store-credentials NymCodeNotary`. Use your Apple Account, team ID and an app-specific password created at account.apple.com. Keep this information on your Mac.
3. Verify the ZIP checksum against the one supplied separately, extract it and open Terminal in the extracted folder. Run `bash sign.command`. If multiple teams are present, pass your team ID as the first argument. You can pass another Keychain profile name as the second argument.
4. The script verifies the kit, signs both architectures and the installer, sends the package to Apple, waits for acceptance, staples the ticket and checks Gatekeeper. It leaves the accepted package next to the script and stages a copy in `~/Library/Application Support/NymCode/Updates`. It never publishes a release to a server.
5. For the first installation, open the resulting `.pkg` and approve Apple Installer. Run `nymcode` in a new Terminal window. The installer accepts the exact alpha.14 executable with its receipt or an earlier signed NymCode from your team. It refuses unrelated executables, symlinks, version collisions and downgrades. Leave Gatekeeper enabled.

## Future releases

Run step 3 for each new signing kit. Alternatively, put an already signed and notarized package from the same team in the Updates folder. Keep its name intact, for example `NymCode-5.0.0-alpha.17-macos-universal.pkg`. NymCode never looks online for a release. New builds must reach this Mac before a prompt can appear.

| Command | What happens |
|---|---|
| `/update` | Recheck this Mac for a newer package. |
| `/update install` | Ask for macOS administrator approval for the offered version. Restart NymCode when ready. |
| `/update off` | Disable the startup check. Manual checks still work. |
| `/update on` | Restore the default and check now. |

The signed installation checks the folder in the background at chat startup. It prompts for the highest newer 5.0.0 alpha without disturbing your draft. Unmanaged interactive chats with history are eligible. Bare, no-history and managed runs skip updates. No GitHub login, package manager, provider account or third-party utility is required. Apple may contact its services to assess the installer.

The filename is a hint. Before installation, NymCode checks the Developer ID Installer team and Gatekeeper. The administrator helper repeats these checks on a private copy and verifies the package identifier and exact version. Test clean installation, upgrade, declined approval and restart on both Apple Silicon and Intel before distribution.

## Preparing the signing ZIP from source

Use the reviewed build checkout, Rust targets and Zig toolchain described in docs/BUILD.md. Set ZIG_DIR to the Zig installation and CARGO_TARGET_DIR to a new build directory. On the release builder run

```sh
export MACOSX_DEPLOYMENT_TARGET=13.0
unset NYMCODE_TRUSTED_GUEST
cargo-zigbuild build --offline --locked --features checkpoint --release \
  --target aarch64-apple-darwin --target x86_64-apple-darwin
python3 -B scripts/prepare_mac_signing.py --target "$CARGO_TARGET_DIR" \
  --zig "$ZIG_DIR" --out NymCode-mac-signing.zip
```

The builder checks the source fingerprint and architecture of both slices. A fingerprint detects stale build inputs. It does not authenticate the publisher.

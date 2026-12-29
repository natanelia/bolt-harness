# Install NymCode from source

On macOS or Linux, install Rust 1.91 or later, Cargo, a C toolchain and a linker. From a trusted copy of the NymCode source, run these commands as your own user.

```bash
bash install.sh --verify
bash install.sh
~/.local/bin/nymcode
```

The first command runs Cargo’s locked build check. It can download dependencies and run build scripts. It does not install the CLI or authenticate the publisher. The second command compiles the locked release with checkpoint support and installs it in `~/.local/bin`. Run it again from a newer checkout to update. Cargo manages the installation. To remove it, run `cargo uninstall --root "$HOME/.local" nymcode`.

## Moving from Bolt

NymCode uses the command `nymcode`, the `NYMCODE_*` environment variables and the `nymcode_*` MCP tools. Update launchers, client configurations and scripts together. The previous `bh` installation remains separate. Keep it to review old journals and finish pending tasks. Export important work before uninstalling it.

NymCode creates a fresh `nymcode` state directory and a separate `~/.nymcode-auth` vault. Sign in with `/login`, review permissions again and configure spending limits before using paid models. Old credentials, permissions, budgets and sessions are not copied. Managed installations must update the launcher to use `NYMCODE_MANAGED_POLICY`. A legacy policy variable blocks startup to prevent an accidental loss of restrictions.

Versioned JSON schemas, digest identifiers and the offline guest protocol keep their original identifiers for compatibility. Historical evidence contains the original command and product names.

## Release record

The [previous alpha.16 downloads](https://github.com/natanelia/bolt-harness/tree/52772b36a2b926e60910f57a508d62ba28f84f61) contain Bolt. Their [checksums](../evidence/alpha16/) apply only to those files. NymCode binaries need a new release. [package_bash.py](../scripts/package_bash.py) builds standalone installers from reviewed Mac and Linux artifacts.

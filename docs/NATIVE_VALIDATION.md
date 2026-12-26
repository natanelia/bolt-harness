# Run Bolt on your own machine

Use the **single-platform** archive for your host. Bolt runs directly from the extracted folder. The installation check expects `bh` or `bh.exe` beside `BUILD.json`. The source ZIP omits the executable and the combined ZIP keeps each one under `bin/`. These steps work offline without an account, Codex CLI, Rust toolchain or guest. Only the self-tests need Python 3.11+.

## Choose the archive

Every filename starts with `Bolt-5.0.0-alpha.9-preview-`. Compare the middle column with the first line of the check summary or with `host.bh_target` in the JSON report.

| Archive ending | Expected native target | Validation scope |
| --- | --- | --- |
| `linux-x86_64.tar.gz` | `linux-x86_64` | [18 native CLI checks](../evidence/alpha9/offline/host.json) |
| `linux-arm64.tar.gz` | `linux-aarch64` | Emulated ARM Linux only |
| `macos-universal.tar.gz` | `macos-aarch64` on Apple Silicon or `macos-x86_64` on Intel | macOS 13+. Cross-compiled slices, inspected Mach-O metadata and ARM code pages. No native Mac run |
| `windows-x86_64.zip` | `windows-x86_64` | Wine on Linux only |
| `windows-arm64.zip` | `windows-aarch64` | ARM Wine on emulated Linux only |

Use a native terminal and Python for host validation. Record Rosetta, Windows x64 emulation on ARM, WSL or any other translation layer separately. A target string alone cannot establish native execution.

## Verify and unpack

Put the archive and a trusted copy of `SHA256SUMS` in a fresh directory outside your project. Open a terminal there and substitute the chosen filename below. **Stop on any command failure or checksum mismatch.** Compare all 64 digits of the hash against the entry for your file. These developer builds have no publisher signature or Apple notarization. Respect your OS trust checks.

### Linux and macOS

```sh
archive=Bolt-5.0.0-alpha.9-preview-linux-x86_64.tar.gz
grep -F "  $archive" SHA256SUMS
case "$(uname -s)" in
  Linux) sha256sum "$archive" ;;
  Darwin) shasum -a 256 "$archive" ;;
esac
```

After verifying the hash, run the following in the same shell.

```sh
tar -xzf "$archive" && cd "${archive%.tar.gz}" &&
  python3 -ISB scripts/check_install.py --out ../bolt-install.json
```

### Windows PowerShell

```powershell
$archive = 'Bolt-5.0.0-alpha.9-preview-windows-x86_64.zip'
Select-String -LiteralPath .\SHA256SUMS -SimpleMatch "  $archive"
(Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
```

Compare the hashes ignoring letter case. After verifying the hash, stay in the same PowerShell session.

```powershell
Expand-Archive -LiteralPath $archive -DestinationPath . -ErrorAction Stop
Set-Location -LiteralPath ([IO.Path]::GetFileNameWithoutExtension($archive)) -ErrorAction Stop
py -3 -ISB .\scripts\check_install.py --out ..\bolt-install.json
if ($LASTEXITCODE -ne 0) { throw 'Bolt installation check failed' }
```

To explore the example files yourself, follow the [offline checkout walkthrough](QUICKSTART.md). Its first commands need only Bolt.

## Read the result

The [installation check](../scripts/check_install.py) runs the four checks below in one command. Look for **Offline tests passed** and a new `bolt-install.json` beside the archive. Omit `--out` for a summary only. Use a fresh report name for a repeat. The fixture declines managed sessions and inherited MCP connections. It never signs you in.

1. The first line should show `5.0.0-alpha.9` and the target above. An unsupported guest is expected outside native Linux x86-64. The [separate guest](RUNNER.md) runs project code only on that supported host.
2. The [portable self-test](../scripts/check_host.py) runs 18 checks in temporary storage, including skill selection, Code Mode, an extension, a rejected edit, private repair, independent replay and stale-source refusal. The [voucher review](../scripts/check_vouchers.py) adds six direct cases and a scripted Code Mode answer with three citations.
3. The [MCP server test](../integrations/mcp/checkout.py) should cite `shop/pricing.py:7` and report four read-only tools. Bolt’s **MCP client** requires a trusted launcher and a Unix socket pair on Linux or macOS. Try the [four-tool walkthrough](ADDONS.md) there.
4. The [interruption test](#interrupt-a-session-after-a-tool-call) expects the child to exit 130. The installation check exits zero only after cancellation and safe recovery agree.

The command reads the included `BUILD.json` automatically and checks the executable’s size and SHA-256 before launch. It checks the version, target, guest profile and checker against the manifest and hashes the executable again at the end. Both Mac targets share one universal executable. The manifest comes from the same archive, so the initial archive check still matters. Keep the report with the archive digest, actual hardware, OS and any translation layer. Provider access, guest isolation and performance need independent tests.

## Interrupt a session after a tool call

To repeat just the interruption step, run the [offline cancellation check](../scripts/check_host_cancel.py) from a native terminal with Python 3.11 or later. Pick a fresh report name for each run. The script uses temporary state. It needs no account, model, guest or compiler. It declines managed sessions.

**Linux or macOS**

```sh
python3 -ISB scripts/check_host_cancel.py ./bh --build BUILD.json --out ../bolt-cancel.json
```

**Windows PowerShell**

```powershell
py -3 -ISB .\scripts\check_host_cancel.py .\bh.exe --build .\BUILD.json --out ..\bolt-cancel.json
if ($LASTEXITCODE -ne 0) { throw 'Bolt cancellation check failed' }
```

The client selects a skill. A Code Mode program calls a named extension to search three terms. The extension and the three terms count as four calls. One term appears only in an unselected file and must return zero matches. The script interrupts Bolt at the next decision with the input pipe open. **The child exits 130. The test exits zero.** Review must match the cancellation and one completed decision. Recovery must restore no grants and replay no effects.

The script sends SIGINT on Unix and targets a separate child process group with Ctrl+Break on Windows. Keep the console open. Mark any translation layer, including Rosetta or Windows x64 emulation, in your report. This exercises a responsive JSON client. Keyboard Ctrl+C, terminal redraw and a stalled reader need separate tests.

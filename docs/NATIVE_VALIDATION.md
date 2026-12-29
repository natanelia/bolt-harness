# Run Bolt on your own machine

> **Legacy release guide.** These instructions use the original Bolt downloads and commands. To install NymCode, follow the [source build and migration guide](BASH_INSTALL.md).

**Use the single-platform archive for your computer.** The unsigned 5.0.0-alpha.14 preview runs from its extracted folder. You can open the terminal and inspect the examples without signing in, installing Codex CLI or setting up a Linux guest. The optional installation test needs Python 3.11 or later.

## Choose the archive

Platform downloads from the website start with `Bolt-5.0.0-alpha.14-preview-app-`. Each contains a short `START.md`, licenses, examples, local adapters and offline checks. Full developer packages omit the `app-` marker and add source code, documentation and measurement records. Use the checksum list for the files you downloaded. Use a native terminal and Python for your processor. For example, choose Windows ARM64 on an ARM laptop even if the OS can run x64 applications.

| Archive ending | Report field `host.bh_target` | Release check |
| --- | --- | --- |
| `linux-x86_64.tar.gz` | `linux-x86_64` | Linux x86-64 smoke test. The separate guest needs [rootless Docker](RUNNER.md#install-the-separate-guest). |
| `linux-arm64.tar.gz` | `linux-aarch64` | Emulated ARM Linux |
| `macos-universal.tar.gz` | `macos-aarch64` on Apple Silicon or `macos-x86_64` on Intel | macOS 13 or later. Both slices receive file-format checks. |
| `windows-x86_64.zip` | `windows-x86_64` | Wine on Linux |
| `windows-arm64.zip` | `windows-aarch64` | ARM Wine on emulated Linux |

The [release checks](../evidence/alpha14/README.md#platform-checks) describe evidence for each platform. A cross-build or emulated test leaves native behavior open. Record any translation layer such as Rosetta, Windows x64 emulation or WSL separately. A target string alone cannot establish native execution.

## Verify and unpack

Use a fresh directory outside your project. Put the chosen archive and a trusted copy of `SHA256SUMS` there, then open your terminal in that directory. **Replace the example filename with the one you chose.** Keep the original names. The commands compare all 64 hexadecimal digits before unpacking. Stop on any error.

These builds have no publisher signature or Apple notarization. A checksum can detect a damaged download. It cannot authenticate the publisher if someone replaced both files. Respect OS trust checks and stop if your OS blocks the executable.

### Linux and macOS

```sh
archive=Bolt-5.0.0-alpha.14-preview-app-linux-x86_64.tar.gz
folder=${archive%.tar.gz}
expected=$(awk -v file="$archive" '$2 == file {print $1}' SHA256SUMS)
case "$(uname -s)" in
  Linux)  actual=$(sha256sum "$archive" | awk '{print $1}') ;;
  Darwin) actual=$(shasum -a 256 "$archive" | awk '{print $1}') ;;
  *)      actual='' ;;
esac
if [ "${#expected}" -eq 64 ] && [ "$expected" = "$actual" ] &&
   [ ! -e "$folder" ] && [ ! -L "$folder" ]; then
  tar -xzf "$archive" && cd "$folder" && ./bh --version
else
  printf '%s\n' 'Stopped. Check the file, digest and destination.' >&2
  false
fi
```

### Windows PowerShell

```powershell
$archive = 'Bolt-5.0.0-alpha.14-preview-app-windows-x86_64.zip'
$folder = [IO.Path]::GetFileNameWithoutExtension($archive)
$rows = @(Get-Content -LiteralPath .\SHA256SUMS -ErrorAction Stop |
  Where-Object { $_.EndsWith("  $archive") })
if ($rows.Count -ne 1 -or $rows[0] -notmatch '^[0-9a-f]{64}  ') { throw 'Check SHA256SUMS' }
$actual = (Get-FileHash -LiteralPath $archive -Algorithm SHA256 -ErrorAction Stop).Hash
if ($actual -ne $rows[0].Substring(0, 64)) { throw 'Archive checksum mismatch' }
if (Test-Path -LiteralPath $folder) { throw 'Choose a fresh directory' }
Expand-Archive -LiteralPath $archive -DestinationPath . -ErrorAction Stop
Set-Location -LiteralPath $folder -ErrorAction Stop
.\bh.exe --version
if ($LASTEXITCODE -ne 0) { throw 'Bolt failed to start' }
```

## Open a chat

Expect `5.0.0-alpha.14`. From the extracted folder, run `./bh` on Linux or macOS and `.\bh.exe` in Windows PowerShell. Type `/help` to explore the controls and `/exit` to leave. To work in a project, open a terminal in its directory and run Bolt using the executable’s absolute path. No system-wide installation is required.

For a [first task](TERMINAL_GOALS.md), check the selected model and permissions before submitting a message. Read only can still send permitted code to the chosen model. Trusted can save eligible project changes. Sandboxed lets you work across folders on private copies. Full access lets commands run as you in any folder, use the network and modify or delete files without further confirmation. The [offline checkout walkthrough](QUICKSTART.md) is a way to try local tools without sending code.

### Preview a file before login

From a new chat in the extracted app folder, type `/read examples/checkout/shop/pricing.py` and then `/view examples/checkout/shop/pricing.py`. Look for `invoice_total`. Type `?`, press Esc and type `/exit`. This checks local file selection, the preview and the editor without granting project access or calling a model.

## Test the installation offline

Stay in the extracted folder. This test needs `bh` or `bh.exe` beside `BUILD.json`. The source ZIP omits the binary. The combined ZIP places executables under `bin/` and supports a [separate host test](BUILD.md#build-the-cli-locally). Choose a fresh report filename outside the package for each run, or omit `--out` to see only the summary.

**Linux or macOS**

```sh
python3 -ISB scripts/check_install.py --out ../bolt-install.json
```

**Windows PowerShell**

```powershell
py -3 -ISB .\scripts\check_install.py --out ..\bolt-install.json
if ($LASTEXITCODE -ne 0) { throw 'Bolt installation check failed' }
```

## Read the result

The [installation check](../scripts/check_install.py) runs the four checks below in one command. Look for **Offline tests passed** and, if requested, a new `bolt-install.json` beside the archive. The fixture declines managed sessions and inherited MCP connections. It never signs you in.

1. The first line should show `5.0.0-alpha.14` and the target above. The [separate guest](RUNNER.md) can run isolated project checks on Linux x86-64. This test uses no guest on any OS.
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

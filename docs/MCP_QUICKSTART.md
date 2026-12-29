# Use NymCode from another coding CLI

Give your client one read-only file through `nymcode mcp`. The example asks where a voucher is deducted and checks the answer against [the actual checkout code](../examples/checkout/shop/pricing.py#L7). NymCode runs as a child process over standard input and output. It needs no account, network listener, model provider or guest VM for this task.

To have **NymCode call another service**, see [Use an MCP tool in NymCode](MCP_CLIENT.md).

## Try it without changing a client profile

Start in the root of a trusted [single-platform NymCode package](../README.md#choose-a-build), or set `NYMCODE_DIR` to its absolute path from your client project. With a source build, set `NYMCODE` to its absolute executable path. The last line in each block is an optional smoke test using Python 3.9+ and the standard library.

**Linux or macOS**

```sh
NYMCODE_DIR="$(pwd -P)"  # From another directory, use e.g. NYMCODE_DIR="/opt/NymCode demo"
NYMCODE="$NYMCODE_DIR/nymcode"
CHECKOUT="$NYMCODE_DIR/examples/checkout"
python3 -IS "$NYMCODE_DIR/integrations/mcp/checkout.py" "$NYMCODE"
```

**Windows PowerShell**

```powershell
$NYMCODE_DIR = (Get-Location).Path  # From another directory, use e.g. $NYMCODE_DIR = 'C:\Tools\NymCode demo'
$NYMCODE = (Resolve-Path -LiteralPath "$NYMCODE_DIR\nymcode.exe").Path
$CHECKOUT = (Resolve-Path -LiteralPath "$NYMCODE_DIR\examples\checkout").Path
py -3 -IS "$NYMCODE_DIR\integrations\mcp\checkout.py" "$NYMCODE"
```

The [example client](../integrations/mcp/checkout.py) initializes the server, lists the tools, calls `nymcode_start` and `nymcode_inspect`, then passes the returned span to `nymcode_finish`. It checks the exact byte range and content, reopens the receipt with `nymcode review` and removes the temporary state. Expect this output from the unmodified example.

```text
The voucher is deducted from merchandise plus delivery.
shop/pricing.py:7  return max(0, merchandise + delivery_fee(merchandise) - voucher_cents)
answered  |  4 read-only tools  |  checkout untouched
```

Append `--config` to the Python command for the JSON `command` and `args` with your absolute paths. This only prints a server definition. The client starts the binary itself when needed.

## Check one file before you register

A saved entry can be enabled even when NymCode cannot read the selected file. To try the exact grant locally, use the paths above. For a different file, set `CHECKOUT` to your project’s absolute root, change `shop/pricing.py` to its project-relative path with forward slashes and choose a short line.

```sh
python3 -IS "$NYMCODE_DIR/integrations/mcp/preflight.py" "$NYMCODE" --base "$CHECKOUT" --read "shop/pricing.py" --line 7
```

```powershell
py -3 -IS "$NYMCODE_DIR\integrations\mcp\preflight.py" "$NYMCODE" --base "$CHECKOUT" --read "shop/pricing.py" --line 7
```

The [preflight](../integrations/mcp/preflight.py) runs NymCode locally, checks the four read-only tools, reads the selected line and checks its citation against the receipt. It uses temporary state and leaves client profiles alone. No model is called. It prints only the JSON server definition on success. Keep it private because it contains your paths.

**The grant covers the whole file.** The line number only selects what the check cites. Review the command and arguments before saving them in a client. Success here leaves client discovery, credentials and model access untested.

## Connect one client

In the same terminal, **switch to the trusted project where you will open your client** before adding the server. Claude Code binds its default entry to that project. NymCode resolves `shop/pricing.py` under the absolute `CHECKOUT` path even when the client starts elsewhere.

For your own file, set `CHECKOUT` to the absolute project root and replace `shop/pricing.py` after `--read` with its relative path. Adjust the question and line number too. The fixture script `checkout.py` and its `--config` output always use the bundled fixture.

**Choose one client.** Use a fresh name if `nymcode-demo` is already taken. Some clients replace an existing registration. On Windows use the installed native executable or its `.cmd` launcher if a PowerShell shim consumes `--`.

Saved registrations persist across launches. Use a trusted client profile. A listing can start other configured servers. Your client controls its own permissions, transcripts, model calls and billing. NymCode grants access only to `shop/pricing.py` through these tools and keeps a [private task record](SESSIONS.md) when a task starts.

### Codex

```sh
codex mcp add nymcode-demo -- "$NYMCODE" mcp --bare --base "$CHECKOUT" --read shop/pricing.py
codex mcp get nymcode-demo --json
```

This saves a global entry. Check `enabled`, the executable and the separate argument strings.

For one session instead, skip the two commands above. Replace both absolute paths in this POSIX shell example. It starts Codex with the same single-file grant and leaves no server entry to remove.

```sh
codex -c 'mcp_servers.nymcode-demo={command="/opt/NymCode demo/nymcode",args=["mcp","--bare","--base","/opt/NymCode demo/examples/checkout","--read","shop/pricing.py"]}'
```

### Claude Code

```sh
claude mcp add nymcode-demo -- "$NYMCODE" mcp --bare --base "$CHECKOUT" --read shop/pricing.py
claude mcp get nymcode-demo
```

The default scope is local to your user and current project. Check for `Connected` in that directory. Start Claude Code normally to use the saved entry. The `--bare` above belongs to NymCode. Claude Code's own `--bare` skipped saved MCP entries in our test. In that mode, supply the server explicitly with `--mcp-config`.

### Pi

```sh
pi mcp add nymcode-demo --exposure direct -- "$NYMCODE" mcp --bare --base "$CHECKOUT" --read shop/pricing.py
pi mcp list --json
```

Pi 1.12.0 has built-in MCP support. This global entry uses `direct` to expose individual tools. Pi's default `codemode` setting is separate from [NymCode Code Mode](CODE_MODE.md). Look for `connected` and four tools. Pi shows the tool names to the model with an underscore in `nymcode_demo`, for example `mcp__nymcode_demo__nymcode_start`.

If your Pi build lacks `pi mcp`, use an MCP-capable version or supply the `--config` output to a trusted stdio adapter. No adapter was tested here.

### Google Antigravity CLI

```sh
agy mcp add nymcode-demo -- "$NYMCODE" mcp --bare --base "$CHECKOUT" --read shop/pricing.py
agy mcp list
```

Check the saved `stdio` entry and its arguments. `enabled` confirms the registration. The signed-out [ACP session test](../evidence/development/cli/MCP.md) required authentication before tool discovery.

## Ask a question

Start a fresh session after saving a server, or continue in the one-session Codex window. The following prompt can consume that client's quota. The Python smoke test above exercises the same question offline.

> Use only the nymcode-demo MCP tools. Call nymcode_start in ask mode with the goal “Where is the voucher applied?” Then call nymcode_inspect for shop/pricing.py with start 7, end 7 and an empty query. Cite the returned span in nymcode_finish and show the file and line.

The read-only inventory is `nymcode_start`, `nymcode_inspect`, `nymcode_discover` and `nymcode_finish`. A successful investigation ends in `answered`. Its receipt records the source reference. No test ran and no patch was verified. Reconnect to open a second task. For private changes and frozen checks see [the full MCP tool contract](CODEX.md#mcp-tools).

## Remove the entry

Skip this step for the one-session Codex command. For a saved entry, run only the command for the client you configured. Return to the same project for Claude Code. Use your chosen server name. This removes the registration. Existing transcripts and task history follow their own retention rules.

| Client | Command |
| --- | --- |
| Codex | `codex mcp remove nymcode-demo` |
| Claude Code | `claude mcp remove nymcode-demo --scope local` |
| Pi | `pi mcp remove nymcode-demo` |
| Antigravity | `agy mcp remove nymcode-demo` |

## What we checked

The [offline checker](../scripts/check_mcp_quickstart.py) used [NymCode 5.0.0-alpha.8](../evidence/alpha8/cli/mcp.jsonl) on Linux x86-64 with temporary profiles, paths containing spaces, one read-only fixture, no external network and no account. All four clients added and removed the entry. These checks used their Linux builds. Native Windows and macOS client behavior remains untested.

| Client | Signed-out result |
| --- | --- |
| Codex 0.172.0-alpha.2 | The experimental app-server listed four tools and returned the cited answer through three tool calls on an ephemeral thread. |
| Claude Code 2.1.358 | `mcp get` reported a connection. The CLI used the saved entry and returned the cited answer through three tool calls. |
| Pi 1.12.0 on Node v24.22.3 | `mcp list --json` listed all four tools. The CLI used the saved entry and returned the cited answer through three tool calls. |
| Antigravity 1.6.4 | `mcp list` displayed the saved command as enabled. |

Pi and Claude Code each sent four requests to a [scripted Messages fixture](../scripts/mcp_messages.py) on private loopback. We disabled built-in tools, checked each tool name, argument set, request ID and response, then compared the final answer with the expected text. Codex used its app-server directly. In all three cases a fresh `nymcode review` returned the identical receipt. This tests tool interoperability. No live inference, account access, billing, repair quality or speed comparison was involved.

For maintainers, use the [Linux staging requirements](../evidence/development/cli/MCP.md#replay) and the system libraries in [the offline read task](../scripts/bench_read_task.py). Omit any unavailable client flags. Supply `--pi` and `--node` together.

```sh
python3 -EsB scripts/check_mcp_quickstart.py --nymcode "$NYMCODE" \
  --codex "$CODEX" --claude "$CLAUDE" --agy "$AGY" \
  --pi "$PI_ENTRY" --node "$NODE"
```

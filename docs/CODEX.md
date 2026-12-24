# Use your Codex subscription

Bolt can accept decisions from your current Codex conversation. It also supports a standalone CLI that invokes the official Codex executable. Choose one route per task. The harness never asks for a token and has no API-key fallback.

## Attach the current client

Use the [Bolt skill](../integrations/codex/bolt/SKILL.md) as instructions for your Codex client. The client needs a trusted executable and access to the selected working directory. You can point the current conversation at that file directly. Installing it globally is optional.

> Use the Bolt skill with my current Codex session. In my checkout, fix the voucher applying to shipping. Allow private edits to shop/pricing.py and reads of shop/shipping.py. Use tests/test_checkout.py as the required test file. Keep my checkout untouched and show the diff and remaining uncertainty.

If the current client can hold an interactive process, it starts a local stdio task like this.

```sh
bh --json fix "Vouchers should discount merchandise only" \
  --provider session --base examples/checkout \
  --file shop/pricing.py --read shop/shipping.py --test tests/test_checkout.py
```

The command waits for structured decisions on stdin. The connected Codex conversation supplies them. Running this command in a plain terminal leaves the controller waiting for input. Use the standalone route below for a terminal that has no controlling client.

### Pick up a private patch

Give the client the earlier task ID and the same paths, provider and checks. The new task ID, allowance and handles belong to the new invocation. Tell the client if your goal has changed. For example, an earlier draft may now have an acceptance contract.

```sh
bh --json fix "Keep delivery charges separate from vouchers" \
  --provider session --base examples/checkout --from TASK_ID \
  --file shop/pricing.py --read shop/shipping.py \
  --contract examples/checkout/acceptance.json
```

This works when the earlier task used those exact files and either had no contract or had the same contract. A task using `--test` must continue with that exact `--test` selection. A client must inspect the restored private revision for new handles. Bolt's `--from` never reruns old decisions.

## MCP tools

To start a Codex conversation with the local tools in scope, substitute absolute paths and use the CLI's session-only configuration. The example uses a shell with POSIX quoting.

```sh
codex -c 'mcp_servers.bolt={command="/opt/bolt/bh",args=["mcp","--base","/work/store","--scope","shop","--test","tests/test_checkout.py"],tool_timeout_sec=140}' \
  "Use only Bolt tools. Fix the shipping voucher issue. Begin with bolt_start in fix mode. Show the result for review."
```

For Windows use `bh.exe` and forward slashes in the TOML paths, for example `C:/Tools/Bolt/bh.exe`. On platforms without the guest, omit `--test` and request a private, unverified patch or use a text contract. An unsupported execution profile blocks execution.

A client that accepts a standard MCP server definition can use this executable and argument list.

```json
{
  "command": "/opt/bolt/bh",
  "args": ["mcp", "--base", "/work/store", "--scope", "shop", "--read", "rules.md"]
}
```

The grant is scoped to one task per server connection. Start a new connection to handle a different task. For a continuation, include `--from` and the task ID in the server launch arguments. The `bolt_start` tool cannot supply an arbitrary parent ID. A static server entry persists those file permissions across launches, so keep its paths narrow. This project does not install an entry into your account.

| Tool | What it can do |
| --- | --- |
| `bolt_start` | Begin a single `ask` or `fix` with a goal. The launch command has already fixed the project, paths, limits and checks. |
| `bolt_inspect` | Return exact lines, a handle or bounded literal matches. An attached `ask` can request a short, unique matching line or grouped full-file reads. |
| `bolt_change` | Validate a batch, seal a private revision and run its required checks. |
| `bolt_run` | Read the current registered evidence using `name = required`. |
| `bolt_discover` | Show workspace, checks or tool schema. |
| `bolt_finish` | Deliver a cited answer or stop with open work. This cannot certify a change. |

[Read-only examples](FILE_TOOLS.md) show how to use `include_line`, verify paged output and cite `files`. A JSON Lines client must wait for the next `decision_required` after the final page. A tool result over MCP delivers the pages together.

MCP stdio supports protocol versions 2024-11-05, 2025-03-26, 2025-06-18 and 2025-11-25. Each JSON-RPC request fits on one line up to 48 KiB. Use unique IDs and serialize decisions. Each tool response includes a text content item with a JSON object containing events or a rejection. A small diff can arrive inline. Use `bh review` for the full patch. Disconnecting stops the local task.

The outer client owns its own account, tools, transcript, retention, quota and exposure. Bolt constrains what its own tools return and change. An attached client may have independent capabilities. Give the client only the permissions you intend it to use. Token totals are unavailable to Bolt on this route.

## Standalone terminal

Install the official Codex CLI and use its ChatGPT sign-in. Use `codex login status` to inspect the local sign-in method. If the provider rejects the sign-in, reauthenticate with the official client in your own terminal. Never paste credentials into this project, chat, a log or a test.

```sh
bh doctor
bh doctor --live
bh ask "Where is delivery calculated?" --base examples/checkout --context shop
bh fix "Keep shipping separate from vouchers" --base examples/checkout \
  --scope shop --test tests/test_checkout.py --max-decisions 8 --max-edits 3
```

The default `--provider codex` starts a fresh ephemeral Codex process per decision. Bolt runs it in an empty staging directory and passes a small JSON schema, instructions, your goal, approved file metadata, recent excerpts and check summaries. The subprocess inherits a minimal environment with user account locations, without API-key environment variables. It requests ChatGPT sign-in, read-only mode, no shell, no web search, and disabled external tool features. An unexpected tool event, lost acknowledgement or ambiguous completion blocks another dispatch. Code inside the project never selects the executable.

Use `--codex /absolute/path/to/codex` for a trusted executable outside the checkout. An explicit `--model ID` pins the requested model. Otherwise your CLI chooses its default. Version and sign-in checks are local observations. They cannot establish live entitlement, quota or the final invoice. Use the standalone route only for your own authorized interactive tasks. Do not use a consumer sign-in in unattended evaluation or CI. `bh check` can run independently without a model.

## Test the local connection

With a trusted native Codex CLI installed, test tool discovery and a complete local MCP round trip from the package directory. The interoperability test is experimental and follows the app-server protocol exposed by `codex-cli 0.172.0-alpha.2`.

```sh
python3 scripts/check_codex.py /absolute/path/to/bh
python3 scripts/check_attached.py /absolute/path/to/bh
```

Both scripts run the official CLI in a temporary profile and use an ephemeral thread. The second checks grouped reads, ten citations and the durable review. The first sends a scripted inspection and two edits against an isolated synthetic text fixture. The first edit must fail its check and the correction must pass. It does not call `turn/start`, request login or load your normal Codex home. This checks the client and server protocol. It cannot establish subscription access.

## Local development evidence

The current Codex conversation drove Python and JavaScript repairs using JSON Lines, a two-attempt TypeScript repair using MCP and a read-only investigation of Bolt’s Rust source. See [session evidence](../evidence/README.md). A separate minimal standalone CLI probe was rejected with HTTP 401. The successful CLI-protocol tests use an offline stand-in. No live standalone model success or subscription charge is claimed.

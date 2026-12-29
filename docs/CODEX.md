# Connect an existing Codex client

For the default standalone provider, follow [Sign in with ChatGPT](CHATGPT.md). The connections below are optional.

## Optional CLI adapter

`--provider codex` explicitly selects the older Codex CLI route. Only this adapter accepts `--codex /absolute/path/to/codex`. The CLI controls its own sign-in and receives a bounded prompt in an empty staging directory. NymCode's direct profile and the CLI's profile stay independent. Selecting `--provider session` attaches an existing caller without invoking a second model in NymCode.

## Attach the current client

Use the [NymCode skill](../integrations/codex/nymcode/SKILL.md) as instructions for your Codex client. The client needs a trusted executable and access to the selected working directory. You can point the current conversation at that file directly. Installing it globally is optional.

> Use the NymCode skill with my current Codex session. In my checkout, fix the voucher applying to shipping. Allow private edits to shop/pricing.py and reads of shop/shipping.py. Use tests/test_checkout.py as the required test file. Keep my checkout untouched and show the diff and remaining uncertainty.

If the current client can hold an interactive process, it starts a local stdio task like this.

```sh
nymcode --json fix "Vouchers should discount merchandise only" \
  --provider session --base examples/checkout \
  --file shop/pricing.py --read shop/shipping.py --focus shop/pricing.py --test tests/test_checkout.py
```

The command waits for structured decisions on stdin. The connected Codex conversation supplies them. Running this command in a plain terminal leaves the controller waiting for input. Use the standalone route above for a terminal that has no controlling client.

When you know the starting file, supply `--focus` alongside its existing read or edit grant. NymCode runs the baseline first, then sends up to the first 100 lines or 12 KiB as an ordinary inspection. The connected client can act on the returned handle in its first decision. Check the base and use the actual span in the observation. An unselected focus path stops the task before model or guest work. Omitting focus leaves the initial selection to the client.

### Pick up a private patch

Give the client the earlier task ID and the same paths, provider and checks. The new task ID, allowance and handles belong to the new invocation. Tell the client if your goal has changed. For example, an earlier draft may now have an acceptance contract.

```sh
nymcode --json fix "Keep delivery charges separate from vouchers" \
  --provider session --base examples/checkout --from TASK_ID \
  --file shop/pricing.py --read shop/shipping.py \
  --contract examples/checkout/acceptance.json
```

This works when the earlier task used those exact files and either had no contract or had the same contract. A task using `--test` must continue with that exact `--test` selection. The client needs fresh handles from the restored revision. An optional focus inspection runs after restoration. NymCode's `--from` never reruns old decisions.

## MCP tools

To start a Codex conversation with the local tools in scope, substitute absolute paths and use the CLI's session-only configuration. The example uses a shell with POSIX quoting.

```sh
codex -c 'mcp_servers.nymcode={command="/opt/nymcode/nymcode",args=["mcp","--base","/work/store","--scope","shop","--test","tests/test_checkout.py"],tool_timeout_sec=140}' \
  "Use only NymCode tools. Fix the shipping voucher issue. Begin with nymcode_start in fix mode. Show the result for review."
```

For Windows use `nymcode.exe` and forward slashes in the TOML paths, for example `C:/Tools/NymCode/nymcode.exe`. On platforms without the guest, omit `--test` and request a private, unverified patch or use a text contract. An unsupported execution profile blocks execution.

A client that accepts a standard MCP server definition can use this executable and argument list.

```json
{
  "command": "/opt/nymcode/nymcode",
  "args": ["mcp", "--base", "/work/store", "--scope", "shop", "--read", "rules.md"]
}
```

The grant is scoped to one task per server connection. Start a new connection to handle a different task. For a continuation, include `--from` and the task ID in the server launch arguments. The `nymcode_start` tool cannot supply an arbitrary parent ID. A static server entry persists those file permissions across launches, so keep its paths narrow. This project does not install an entry into your account.

| Tool | What it can do |
| --- | --- |
| `nymcode_start` | Begin one `ask` or `fix` with a goal. Optional `focus` selects the first inspection inside the launcher's fixed grant. |
| `nymcode_inspect` | Return exact lines, a handle or bounded literal matches. Use `queries` to group 2–4 independent literal searches and `include_line` for a short, unique matching line. An editable `citation.span` can be used directly in `nymcode_change`. Whole-file reads via `files` require `ask`. |
| `nymcode_change` | Validate a batch, seal a private revision and run its required checks. |
| `nymcode_run` | Read the current registered evidence using `name = required`. |
| `nymcode_discover` | Show workspace, checks or tool schema. |
| `nymcode_finish` | Deliver a cited answer or stop with open work. This cannot certify a change. |

For [exact opening lines](FILE_TOOLS.md#start-at-known-lines), set `focus` to a value such as `shop/pricing.py:4-7,shop/shipping.py:1-7`. For a known starting file, send `{"mode":"fix","goal":"Preserve the delivery charge","focus":"shop/pricing.py"}` to `nymcode_start`. Its result can contain an `inspect` observation before the first decision. [Read-only examples](FILE_TOOLS.md) show how to group searches, use `include_line`, verify paged output and cite `files`. A JSON Lines client must wait for the next `decision_required` after the final page. A tool result over MCP delivers the pages together.

MCP stdio supports protocol versions 2024-11-05, 2025-03-26, 2025-06-18 and 2025-11-25. Each JSON-RPC request fits on one line up to 48 KiB. Use unique IDs and serialize decisions. Each tool response includes a text content item with a JSON object containing events or a rejection. A small diff can arrive inline. Use `nymcode review` for the full patch. Disconnecting stops the local task.

The outer client owns its own account, tools, transcript, retention, quota and exposure. NymCode constrains what its own tools return and change. An attached client may have independent capabilities. Give the client only the permissions you intend it to use. Token totals are unavailable to NymCode on this route.

## Test the local connection

See the [direct sign-in tests](BUILD.md) for a loopback-only OAuth issuer, model catalog and streamed repair fixture. They run with an empty executable search path and no real account.

For a client that has already opened a thread, send `mcpServerStatus/list` with both `threadId` and `serverName`. Codex can then reuse that thread’s server connection. A global inventory request can start another helper. Releasing a thread with `thread/unsubscribe` does not confirm helper termination. The [lifecycle comparison](../evidence/alpha6/RESULTS.md#cost-of-going-through-codex) records abnormal helper exits, including after successful reviews.

With a trusted native Codex CLI installed, test tool discovery and a complete local MCP round trip from the package directory. The interoperability test is experimental and follows the app-server protocol exposed by `codex-cli 0.172.0-alpha.2`.

```sh
python3 scripts/check_codex.py /absolute/path/to/nymcode
python3 scripts/check_attached.py /absolute/path/to/nymcode
```

Both scripts run the official CLI in a temporary profile and use an ephemeral thread. The second checks grouped reads, ten citations and the durable review. The first sends a scripted inspection and two edits against an isolated synthetic text fixture. The first edit must fail its check and the correction must pass. It does not call `turn/start`, request login or load your normal Codex home. This checks the client and server protocol. It cannot establish subscription access.

## Local development evidence

The current Codex conversation drove Python and JavaScript repairs using JSON Lines, a two-attempt TypeScript repair using MCP and a read-only investigation of NymCode’s Rust source. See [session evidence](../evidence/README.md). An earlier probe of the optional CLI route returned HTTP 401. The direct provider has been exercised with synthetic signed tokens and model streams. No successful live sign-in, model call or charge is claimed.

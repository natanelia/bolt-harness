# Use an MCP tool in NymCode

NymCode can take either side of a local Model Context Protocol connection.

- **As a client**, NymCode can ask a selected service one specific read-only question. A trusted launcher supplies the connection. The agent can decide whether the answer would help with the task.
- **As a server**, `nymcode mcp` gives another client access to NymCode's inspection, private editing and checking tools within a fixed selection. See the [setup guide for Codex, Claude Code, Pi and Antigravity](MCP_QUICKSTART.md).

Both work without installing Codex. The client preview uses a Unix socket pair on Linux and macOS. The server uses ordinary standard input and output.

## Try the client in one command

Open the extracted Linux or macOS package in your terminal. In a source checkout, replace `./nymcode` with the path to your trusted binary. It needs Python 3.10 or newer and the included checkout fixture. No sign-in, network connection, project execution or API key is needed.

```sh
python3 -IS integrations/addons/handbook.py ./nymcode
```

A local handbook service knows the voucher policy. A scripted session combines one handbook lookup with two exact source reads in a single [Code Mode](CODE_MODE.md) program. For 500 cents of goods, a 550-cent delivery fee and a 750-cent voucher, the checkout expression gives 300 cents. The policy gives 550. NymCode cites both source spans. The arithmetic is an illustration for review. The example leaves the checkout untouched and removes its temporary state on exit.

Add `--probe` to list the handbook tool and its schema without calling it. Compare the returned inventory ID to the [reviewed profile](../integrations/addons/handbook.json). The [complete launcher](../integrations/addons/handbook.py) runs a fixed example service and the selected NymCode binary. It accepts no external server command.

## Check both ends with one NymCode installation

Run the [local transport exercise](../scripts/check_mcp_pair.py) from the same package with Python 3.11+. It creates its own private Unix socket pair. The [recorded exchange](../evidence/alpha8/offline/pair.json) used Linux x86-64.

```sh
python3 -ISB scripts/check_mcp_pair.py ./nymcode
```

Two NymCode processes get different temporary read-only projects. The client sees the server's four inspection tools. A deliberate inventory mismatch must stop before the server starts a task. A second, approved call opens `fees.py:1` on the service side. The client then cites `invoice.py:1` in its own answer. Each side issued an `s1` handle. The exercise checks that the citation points to the client's bytes and the advisory preview stays out of its journal.

The client can make one call. Closing the connection ends the unfinished service task with a cancellation receipt, even when the client independently answers the question. Use an attached MCP client that supports follow-up calls to drive a full NymCode session. This synthetic test pins one known binary at both ends. An independent service still needs its own identity and permissions reviewed.

## Supply a rule from your own project brief

The [local reference launcher](../integrations/addons/library/README.md) can serve one reviewed, external Markdown or plain text file up to 4 KiB. First preview the exact text and command. Then run `ask` or `chat` with the approved digest. A change to the reference or command requires another review. The reference is advice. It cannot grant source access or satisfy a required check. If the agent requests the reference, the selected provider may receive its text.

## Connect a reviewed service

1. **Select the origin outside the project.** A trusted launcher verifies the service identity, principal, version and execution boundary. The service must be authorized for the exact read, non-billable and restricted independently. NymCode cannot enforce the service's behavior. A server hint, profile name or digest alone cannot establish identity or safety.
2. **Probe once.** Give `nymcode mcp-probe --base PROJECT --json` a fresh connection as described below. Review `result.server`, `version`, `protocol`, `tools` and `inventory` in the terminal event. The probe exchanges `initialize`, `notifications/initialized` and `tools/list` only. Treat all returned text as untrusted data.
3. **Pin one call.** Save a `bolt.mcp/1` JSON profile outside the selected project. Use your reviewed inventory ID, exact tool name and fixed object arguments. Never include credentials, bearer tokens or signed URLs. The entire profile must fit 16 KiB. A user-readable alias and principal use lowercase ASCII letters, digits and single separating hyphens, up to 64 bytes each. The description is limited to 512 UTF-8 bytes. Review with `nymcode addons --base PROJECT --mcp-server PROFILE.json --json` without a connection.
4. **Check before starting a task.** From the trusted launcher, give `nymcode mcp-probe --base PROJECT --mcp-server PROFILE.json --json` a fresh connection. A match returns `profile_matches: true`, `tool_invoked: false` and the full `selection` binding. Compare it with the offline `result.addons.mcp`. NymCode checks the inventory digest, exact name and tool hints. The probe sends no profile arguments, calls no tool and confers no permission. It cannot verify the business meaning of a tool or the behaviour of its service.
5. **Attach a fresh connection.** Launch `nymcode ask`, `nymcode fix`, `nymcode run` or `nymcode chat` with the usual source and provider selections plus `--mcp-server PROFILE.json`. In chat, `/mcp` shows the selection and whether the connection was consumed. `/mcp clear` drops the selection. Each connection permits at most one exchange across all turns. A new connection and selection are required to call again.
6. **Review the evidence.** Check the advisory observation, cited source or frozen contract, and the separate `usage.mcp_requests` count. An MCP observation cannot satisfy an assertion or supply a source citation on its own. A paid provider receiving the observation still uses its ordinary account and budget.

A running task rechecks its own connection even if a probe succeeded. The [bounded TLA+ model](../experiments/addons/preflight/model/README.md) tests this rule across revocation, changed inventories and lost acknowledgements. To check both paths with real local pairs and the bundled handbook on Linux or macOS, run `python3 -ISB scripts/check_mcp_profile.py /absolute/path/to/nymcode` from this checkout with Python 3.11 or newer. It uses temporary fixture policies in an unmanaged test environment. One separate task makes a read-only advisory call. The offline and live previews never invoke that tool.

The profile for the example has this shape.

```json
{
  "schema": "bolt.mcp/1",
  "name": "handbook",
  "principal": "demo",
  "inventory": "bc9cdde7c03fba856c091bb52f761cc634dbad0df1b118a7ceb67aa12e9547e5",
  "tool": "handbook.lookup",
  "arguments": {"topic": "shipping"},
  "description": "Find the checkout example’s voucher policy.",
  "read_only": true
}
```

## Transport and trust

Create one fresh anonymous `AF_UNIX/SOCK_STREAM` socket pair before launching either party. The selected service uses one end for both standard input and standard output, with separate diagnostics. Pass the other end as the only additional inheritable descriptor to NymCode. Set `NYMCODE_MCP_FD` to its decimal descriptor number, at least 3. Keep the service and NymCode under the same local user. Close the launcher's copies immediately after launching. Use a minimal environment and preserve any mandatory managed policy on NymCode. Never route the agent's stdin or stdout to that descriptor.

The kernel identifies the creator of the pair. The launcher is responsible for authenticating the current holders, restricting permissions and preventing descriptor transfer. NymCode validates the local channel and marks it close-on-exec before starting workers. NymCode launches no server, follows no service URL, discovers no repository configuration and provides no credentials or client callbacks. The peer receives protocol negotiation, NymCode’s client name and version, a tool list request and the fixed call. No model-provided arguments or source file contents are forwarded. Data supplied by the service can reach the selected model or attached client. Review both directions before connecting.

The [managed policy](POLICY.md) right `mcp` is required for the probe and client selection. Source, model and `code_mode` rights are checked independently. `--no-history` cannot authorize an exchange. Only the explicitly selected agent task can call the peer. Offline `nymcode code` and [extension packs](EXTENSIONS.md) cannot.

## What the model sees

The model gets the alias, description, invocation shape and availability. It may use the following single operation without freeform Code Mode.

```json
{"op":"run","name":"mcp","input":"{\"name\":\"handbook\"}"}
```

With `--code-mode`, the same grant can be used once inside a program.

```js
const rule = await tools.mcp({name: "handbook"});
const source = await tools.read({path: "shop/pricing.py", start: 7, end: 7});
return {rule: rule, source: source};
```

A changed alias, extra argument, unsupported callback or second use fails. Tool definitions and returned instructions never broaden rights. Skill advice has the same limitation.

## Limits and recovery

- Supported protocol dates are 2025-11-25, 2025-06-18, 2025-03-26 and 2024-11-05. The peer must advertise tools. One complete page of up to 64 tools is supported. The inventory digest binds the negotiated initialization and complete list, including annotations and schemas. A mismatch blocks `tools/call`. A service explicitly indicating a mutating or destructive tool cannot be used for that call.
- The complete exchange has a five-second deadline within the task deadline. JSON Lines frames are bounded to 64 KiB. Up to 16 text blocks or a structured object are accepted. Advisory data is limited to 16 KiB. Code Mode also has its own smaller final result limit. Incomplete frames, duplicate fields, sensitive data, media and unsupported notifications fail closed. Screening cannot guarantee confidentiality.
- Before contacting the peer for an agent request, NymCode writes a durable intent tied to the task, revision, exact arguments and reviewed profile. The receipt binds digests, principal and tool identifiers. It omits the profile path, raw arguments and tool output. Treat the selected principal and tool names as visible metadata. An author can still quote tool data in an answer.
- If the call might have reached the service and its response cannot be confirmed, NymCode preserves the pending effect and returns exit 6. Use `nymcode review TASK` and reconcile independently with the service. No automatic retry, green verdict or export is allowed. Closing a client cannot undo an external action.

Run `python3 -EsB scripts/check_mcp_client.py /absolute/path/to/nymcode` to exercise the local protocol, permissions, one-use behavior, inventory changes and interruption cases.

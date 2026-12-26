# Four add-ons in a real checkout review

The [walkthrough](../../../docs/ADDONS.md) uses a local handbook and a two-decision fixture. Run it with the release package in a Linux or macOS terminal. The archived evidence below was collected on Linux x86-64.

```sh
python3 -EsB scripts/check_agent_addons.py ./bh
```

In the [selected session](agent-addons.json), the skill suggested what to inspect. The extension found the function and Code Mode combined the results with one read-only Model Context Protocol call. Bolt cited the checkout and independently replayed the result. With all grants removed the same request was blocked before an MCP call. The example checkout stayed unchanged in both cases.

The [private repair](../pricing/README.md) continues through an actual guest-backed test, export and independent recheck. A skill can guide an investigation. A tool can return observations. Neither can authorize a new operation or declare the result verified.

## What ran

| Record | Coverage | Limit |
| --- | --- | --- |
| [Host](host.json) | 18 operations including private editing, guarded export, denied traversal and stale evidence | Text checks, no project execution |
| [Sign-in](login.json) | 14 released-binary cases and 66 cases with a separate test executable, including cancellation, rotation and ambiguous outcomes | Simulated services, no live entitlement, credentials or charges |
| [Local route](local.json) | 16 checks including authenticated requests and interruption | Scripted local peer |
| [MCP client](mcp.json) | 15 cases covering selection, invocation and error handling | Local Unix socket pairs |
| [Profile probe](profile.json) | 14 cases including revoked grants and changed inventories. A matching probe ended at `tools/list`. Only the explicitly selected task sent `tools/call`. | A probe consumes its connection. A later task requires a fresh connection and revalidation. |
| [Two Bolt processes](pair.json) | A stale inventory was blocked. A valid preview left the server task cancelled and the client citing only its own selection. | One approved advisory call |
| [Interruption and restart](stop.json) | Eight conditions with 24 follow-up attempts. Unconfirmed calls retained their pending state. | Restart cannot prove whether a remote call completed. |
| [Five installed clients](../cli/mcp.jsonl) | Bolt, Codex, Claude Code and Pi produced the same checkout citation. Antigravity registered, listed and removed the configuration. | No model service or account. No Antigravity invocation result. |

## Replay the records

From the package root, Python 3.11 or later can check these records offline. The release audit covers the separate client, interruption, pricing and guest-backed evidence.

```sh
python3 -EsB scripts/audit_offline.py evidence/alpha8/offline
python3 -EsB scripts/audit_addons8.py
python3 -EsB scripts/check_alpha8.py
```

The first two commands accept `--binary /path/to/bh` to compare the local Linux x86-64 artifact. To run the examples yourself, see the [MCP client](../../../docs/MCP_CLIENT.md), [server setup](../../../docs/MCP_QUICKSTART.md) and [portable review kit](../../../integrations/addons/review-tools/README.md).

# What Bolt can do without a paid account

Use the [four add-ons together](../../../docs/ADDONS.md) from a trusted single-platform package on Linux or macOS. The examples use temporary selections and a scripted local peer. No live subscription, cloud model or billing service was involved.

```sh
python3 -EsB scripts/check_agent_addons.py ./bh
python3 -EsB scripts/check_vouchers.py ./bh
```

In the [selected session](agent-addons.json), a skill suggested where to look. Code Mode combined a named extension, a source read and one approved MCP handbook call. The answer cited the checkout. With grants removed, Bolt stopped before contacting the MCP server. The [second review](vouchers.json) used a different extension. It returned three citations, used the full eight-call allowance and made no changes. The [repair](../pricing/README.md) continued through a private edit, guest checks, export and an independent recheck.

## What ran

| Record | Observation | Scope |
| --- | --- | --- |
| [Host](host.json) | 18 local operations including a guarded export and stale evidence | Linux x86-64 with text checks |
| [Pack previews](pack.json) | Listed 68 selections and blocked 272 | 340 synthetic combinations |
| [Grouped search](groups.json) | 59 cases with a 24-hit limit per literal and eight calls per program | No history or changes |
| [ChatGPT](login.json) | 14 release cases and 66 with a test build | Simulated sign-in peers. Live service access is unknown. |
| [Bedrock](bedrock.txt) | Converse and replay test passed | Test-only peer, no AWS billing |
| [Local route](local.json) | 16 checks including a private edit and interruption | Scripted model replies |
| [MCP client](mcp.json) | 15 cases covering invocation and error handling | Local Unix socket pairs |
| [Probe](profile.json) | 14 cases including revoked grants, stale profiles and a preview ending at tools/list | A later call requires a new connection and revalidation |
| [Two Bolt processes](pair.json) | The matching pair authorized a preview. A mismatched inventory stopped the client. | One advisory operation |
| [Windows x64](mcp-windows-x86_64.json) and [ARM64](mcp-windows-arm64.json) | Profile preview and four unsupported calls per target | Wine compatibility, no live service |
| [Interruption](stop.json) | Eight cases spanning interruption, process exit and revocation | Includes an unresolved outcome |
| [Guest](guest-profiles.txt) | Two profile and cleanup tests | Offline Python, JavaScript and TypeScript fixtures |
| [Cancellation](cancel.json) | Ctrl-C produced exit 130 after one completed decision | Responsive output |
| [Upgrade](upgrade.json) | 20 checks covering old receipts, new sessions, reopened work and stale claims | [Alpha.8 to alpha.9](../../../docs/SESSIONS.md) |

## Replay

From the root of the full package on Linux, run the evidence checks with Python 3.11+. The scripts read recorded outcomes. They run no project code.

```sh
python3 -EsB scripts/audit_offline.py evidence/alpha9/offline
python3 -EsB scripts/check_alpha9.py
python3 -EsB scripts/check_release9.py
```

The last command also checks the study files and formal reports. Use `--binary /path/to/bh` with it to check a specific Linux x86-64 binary. Refer to [MCP client setup](../../../docs/MCP_CLIENT.md), the [stdio server](../../../docs/MCP_QUICKSTART.md) and the [portable review kit](../../../integrations/addons/review-tools/README.md) for the operation and its limits.

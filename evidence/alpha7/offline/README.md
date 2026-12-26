# Checkout repair and tool boundaries

26 December 2026 · Linux x86-64 · Bolt 5.0.0-alpha.7 · [Run the walkthrough](../../../docs/ADDONS.md)

A 3,000-cent voucher on a 2,400-cent order removed the 550-cent delivery fee. The intended charge was 550 cents. The [frozen test](../../../examples/checkout/tests/test_checkout.py#L9) caught the difference. The [patch](checkout.patch) moves the delivery fee outside the discount. The offline audit reconstructs it from the example and compares its SHA-256 with the export.

| Step | Observed result |
| --- | --- |
| [Investigate](agent-addons.json) | A scripted local model used Code Mode, the named extension and a read-only MCP tool under a selected skill. The receipt points to lines 4 and 7. Without the grants the request stopped before the MCP call. |
| [Fix](repair.json) | Two authenticated local requests, one handbook call, a private edit and two fresh guests. The same assertion failed before and passed after. All four tests passed on the candidate with no skips. |
| [Check the export](repair.json) | A new task checked the exact exported diff on the same base in two more fresh guests. The revision, checker, test inventory and outcomes matched. No model or MCP requests. |
| [Interrupt](stop.json) | Eight signal, crash and revocation cases. An unacknowledged call stayed unresolved. Twenty-four subsequent opens for recovery, review and export sent no new MCP messages. |

The fixtures use scripted replies. They establish tool orchestration and receipt consistency. The Python adapter observes assertions in the guest process. The rule and expected patch are known to the test driver. Human review remains pending. These are functional trials under concurrent build load and cannot establish model quality, paid-provider performance or typical latency.

Other checks cover [18 host operations](host.json), [15 MCP client cases](mcp.json), [16 local peer checks](local.json), [80 offline login cases](login.json) and [discovery in five CLIs](../cli/mcp.jsonl). Login used 14 checks of the release executable and 66 checks of a separate Rust test executable. These use synthetic identities. No real account entitlement, billing or external service was exercised. The CLI trial reached a cited answer with Bolt, Codex, Pi and Claude Code. Antigravity covered registration, listing and removal.

## Check the records

Run from the source root. Use Python 3.11+ on Linux. These commands read the saved results and current source without launching a guest or model.

```sh
python3 -EsB scripts/audit_offline.py
python3 -EsB scripts/check_addon_repair.py --audit evidence/alpha7/offline/repair.json
```

For a fresh trial [follow the local example](../../../docs/ADDONS.md). An installed matching guest is needed only for the repair. The [host](../../../scripts/check_host.py) and [interruption](../../../scripts/check_mcp_stop.py) drivers use temporary files and the executable you supply.

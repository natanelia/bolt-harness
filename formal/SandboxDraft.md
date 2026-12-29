# Continuing a private draft

“Now test that change” starts a new task against the active proposal. The
chat retains a task ID and digest. NymCode must reopen the receipt and rebuild
every changed file before calling the model. Reconstruction alone gives
the next guest access to **zero** files.

[SandboxDraft](SandboxDraft.tla) continues the [Sandboxed chat model](SandboxedChat.md).
The two files below represent a script and a helper. Numbers identify byte
strings. The full second diff is relative to disk, even when only the
helper was inspected during the edit.

| View | Script | Helper | Guest visibility in a new task |
| --- | ---: | ---: | --- |
| Disk | 10 | 20 | None |
| Original private proposal | 11 | 21 | None |
| Second proposal after editing the helper | 11 | 22 | None |
| Reopen only the script | 11 | 22 | Script only |
| Reopen both files | 11 | 22 | Script and helper |

## Rules

| Invariants | Implementation boundary |
| --- | --- |
| `Host`, `Released`, `BaseOnly` | [Chat commands](../src/chat.rs) and [memory](../src/chat/memory.rs) retire the active reference on `/base`, grant change, restart or forget. `/base` keeps the receipts, permission and cache identity. Nothing applies a patch. |
| `Review`, `Retained` | A read-only question within Sandboxed access, a run or a failed follow-up keeps the latest completed proposal. Default `/review` selects that proposal even if the most recent task had no diff. Choosing the **Read only permission** releases it. |
| `Local`, `NoCarry` | [Resolve authority](../src/chat/start.rs) again in the same terminal. A renewed grant has a new generation. Start without old handles, loaded bytes or execution results. |
| `Required`, `Fresh`, `Rebuilt` | [Draft restoration](../src/sandbox.rs) matches both identifiers, validates the complete receipt, checks every input, reapplies the patch and compares the reconstructed diff. [Dispatch](../src/agent.rs) requires current inputs and authority. Missing or stale evidence stops the call. |
| `Unopened`, `Guest`, `Exact` | Restored files can appear in the catalog. Only fresh inspections can supply [guest inputs](../src/agent/sandbox.rs) or new handles. Edit against the private bytes. |
| `Private`, `History`, `Progress` | A finished private change advances the reference after durable completion. Rebuild the full disk-relative proposal, preserve both receipts and keep the result unverified. A failed final edit or missing finish cannot replace the draft. |

## Bounds

The [report](SandboxDraft.report.json) records 401 generated states, 238
distinct states and depth 18 per engine. TLC 1.8.0 and tla-ts 0.0.24 check
[16 invariants](SandboxDraft.cfg) and termination under weak fairness.
Both must reject 67 mutations and reach 18 witnesses at their specified
shortest depths. The deepest cases review the newer proposal after an
answer or a failed command.

The model starts with a completed two-file proposal. It follows one
additional edit of the helper and a subsequent request. It represents the
archive with completed proposals only. Other receipts can remain in the
journal. A guest run requires the script. An unopened helper is omitted.
A failed inspection gives no new handle. An old span refers to a handle
from a different task, even if the same short name is issued again.

The model assumes trusted checks of file identity, exact bytes, digest,
grant generation and journal durability. A missing record is a simulated
failed lookup. The local review operation selects an ID and makes no
freshness claim. The [terminal regression](../scripts/check_sandbox.py)
exercises the implementation separately.

## Reproduce

The [driver](check_sandbox_draft.py) runs sequentially. Use a new output
path and the [locked engines](README.md#run-locally). The first two commands
only inspect local evidence.

```sh
python3 -ISB formal/check_sandbox_draft.py --audit
python3 -ISB formal/test_sandbox_draft.py
python3 -ISB formal/check_sandbox_draft.py --tlc-jar "$TLC" --replay unopened_helper
python3 -ISB formal/check_sandbox_draft.py --tlc-jar "$TLC" --replay FailureKeeps
python3 -ISB formal/check_sandbox_draft.py --tlc-jar "$TLC" --out /tmp/SandboxDraft.new.json
python3 -ISB formal/check_sandbox_draft.py --audit /tmp/SandboxDraft.new.json
```

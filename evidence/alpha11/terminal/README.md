# Local chat and sign-in controls

Linux x86-64, 28 December 2026. The terminal was the pinned [alpha.11 executable](../runtime/README.md). The model replies, reported usage and accounts were fixtures. No provider entitlement, real sign-in, cloud model answer, bill or provider cache hit was measured. These are smoke tests. The elapsed values in individual receipts are single observations.

| Question | Observation |
| --- | --- |
| Does sign-in require Codex? | [14 release cases and 66 test-only cases](login.json) ran with an empty PATH. The [driver](../../../scripts/check_login.py) uses a local peer and a separate Rust test target for the simulated account flow. [13 terminal scenarios](signin.json) approved zero sign-ins. |
| Does Bolt retain the right context between turns? | The [conversation suite](conversation.json) made 217 scripted requests. It checked references, corrections, drafts, repeated reads, invalid usage, scope changes, coaching and recovery. [18 separate prompts](memory.json) used five namespaces and one static prefix. |
| What if a project has thousands of files? | The [8,192-file catalogue](catalog.json) checked 128 pages. Six requests ranged from 3,225 to 9,816 raw UTF-8 prompt bytes, excluding the schema. The original checkout remained intact. |
| Can Bolt surface a missing check? | The [goal suite](goal.json) returned partial on a mismatched baseline. A separate [text repair](repair.json) restored a failed submission, reached a verified private patch and preserved the checkout. [Guided checks](guided.json) distinguish a saved proposal, a private candidate and no candidate across 16 tasks. |
| Can I change what Bolt loads and displays? | [Project skills](project-skills.json) loaded on demand and stale input was blocked. [Status line controls](status.json) cover nine scenarios, including narrow windows, keyboard editing, order, persistence and invalid settings. |

The records for goals, text repair, catalogue and sign-in carry the executable and driver digests. Other files are short summaries captured alongside them. To check the actual Sandboxed guest and folder behavior, use the [separate runtime evidence](../runtime/README.md).

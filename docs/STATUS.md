# Bolt 5.0 implementation status

25 December 2026 · Development preview · [Master PRD, revision 2](PRD.md)

**Gate B remains open.** Bolt is a terminal coding agent. It can investigate selected code, work through successive edits, retain the first candidate that meets the declared checks and deliver an inert patch for review. The same checker handles diffs from other tools. A successful check establishes the recorded contract on that revision. Broader correctness, live provider performance and developer acceptance require separate evidence.

## What you can try

| Goal | Entry point | Current boundary |
| --- | --- | --- |
| Investigate | `bh chat`, `bh ask`, `bh files`, `bh search`, `bh read` | The local commands use no model. The agent can send approved excerpts to its selected provider. Citations identify inspected source. Their relevance still needs judgment. |
| Repair or change behavior | `bh fix` or `bh run --json` | Explicit source grants. Python, JavaScript and TypeScript function checks and registered test files require the [offline Linux x86-64 guest](RUNNER.md). A text contract checks bytes or file presence. |
| Check a proposed change | `bh check --patch` or `bh check --candidate` | Supply the same base, selection and contract. [Regrading](CONTRACTS.md#repair-under-additional-checks) can add cases without revising old expectations. No model required. |
| Review | `bh review`, `bh explain`, `bh revisions` | Inspect behavior, omissions, private diffs, obligations, interventions, usage and timing. Use [`/accept`, `/revise` or `/reject`](CONTRACTS.md#receipt-review-and-cost) for one confirmed decision on the displayed candidate. |
| Deliver | `bh export`, `bh verify-export`, `bh apply --preview` | Fresh destinations outside the project. Host replacement is disabled. `bh undo` produces a guarded inverse proposal. No commit, signing, push or PR. |
| Continue | `bh session`, `--from`, `--fork`, `--at` | Reopen references, continue a private patch or branch from an earlier attempt with fresh checks and authority. An unresolved effect blocks continuation. |
| Connect | `bh login`, `bh models`, `bh doctor` | [Direct ChatGPT](CHATGPT.md) works independently of the optional Codex adapter. [Bedrock](BEDROCK_BUDGET.md) and a local model socket have separate preview routes. A configured account, catalog access and inference access are distinct. [CPU model trials](../evidence/development/local/README.md) use synthetic TypeScript. |

## Gate A · Report to reviewed patch

| Evidence | Established | Still open |
| --- | --- | --- |
| [Stale-link fixture](../tests/fixtures/lanes/) and [three delivery paths](../formal/README.md) | Scripted, attached and external patch paths share a checker. Clearing every link violates the surviving connection. Protected inputs, incomplete results and wrong revisions have negative controls. | Repeat the full positive and negative set on each release candidate. Retain the actual model route, environment, failed attempts and human review record for a field deployment. |
| [CPython report](../evidence/development/cpython/README.md) | The private repair went from 10/16 to 16/16. An external Codex patch passed the same 16 examples. | These are selected examples on one module. They do not establish compatibility with the complete upstream suite. |
| [camelcase issue 119](../evidence/development/camelcase/README.md) | A 22/22 initial result became 22/32 with more examples. [Another repair](../evidence/development/extended-fork.json) restored 32/32 without rewriting the original. | Added examples are development evidence. Separate unseen grading and independent review are required for a qualified success. |
| [Timing and memory](RUNTIME.md) | Receipts separate intervals, decision gaps, first eligible candidate and known or unknown usage. [Paired regressions](../evidence/development/early-rejection.md) and [one-edit retry ordering](../evidence/development/retry-first.md) count avoided and added guest launches. | Authenticate, measure and reconcile actual endpoint usage. Count review time, retries, idle waits, abandoned work, maintenance and delayed regressions in end-to-end comparisons. |

## Gate B · Runtime, agent and authority

### Decisions and interaction · PRD sections 1–3

- `bh explain` exposes source observations, the obligation for each check and its origin, preserved neighbors, evidence references, authority and open human judgment. Changing a selected file invalidates dependent facts. A negative search covers the whole selected scope. New tasks revalidate the boundary. General shared in-flight work across subscribers and narrower check reuse remain unproved.
- [Exact spans and grouped reads](FILE_TOOLS.md), atomic private edit batches, explicit creation or removal grants, deterministic recipes and frozen regression groups are implemented. A stale span cannot authorize a write. A required source contradiction can stop a check early. Only complete passing evidence qualifies. Broader tool presentations, richer language-aware inspection, hidden external grading, legitimate test migrations and flake exceptions need independent development.
- A developer can [answer one missing expectation](CONTRACTS.md#answer-one-missing-expectation) in chat or on the CLI. The answer binds to the reviewed file and is tracked separately in the receipt. Multiple open expectations require an updated contract. Performance and visual acceptance, broader compatibility rules and dialogue for underspecified requests remain incomplete.
- The native editor supports incremental rendering, normal scrollback, bounded multiline paste, grapheme movement, cancellation, editable failed submissions, `/why`, `/help-level` and `/forget`. `/resume`, `/fork` and `/rewind` operate on private work. A verified patch can be held while a requested explanation is produced. Arbitrary later explorations need an explicit child task. Test real SSH connections, screen readers and native console behavior under load.
- The bounded CLI has versioned JSON events, outcome precedence, `-p`, `--print` and [bare mode](POLICY.md). History pages carry watermarks. General multi-client delivery, lag recovery and backpressure across every display path remain open.

### Scheduling, memory and source · PRD sections 4–6

- One foreground process owns a task. The [timing trace](RUNTIME.md) records measured host intervals and available guest measurements. Optional launchers reuse a stopped outer container under explicit controls. A fresh guest runs each check. No general speculation or idle worker pool is enabled. A fully separated reducer, fairness across sessions, cancellation under every form of stalled I/O and actual dependency graphs for concurrent dispatch remain open.
- Bounded source windows, provider frames, dual-stream diagnostics, [memory admission](RUNTIME.md#shared-memory-admission), loss reporting and platform-specific counter support are present. The shared admission pool limits participating controllers. The PRD's owned-byte envelope, aggregate descendant limits on every host and external inference memory have not been established. Treat process counters, guest counters and aggregate host peaks separately.
- A [names-only listing](FILE_TOOLS.md#find-a-file-by-name) checks file membership without reading contents. The [live reader](FILE_TOOLS.md#read-distant-lines-without-a-model) checks exact content and membership again before disclosure. Private edits use sealed selections independent of Git's index and refs. A live scan cannot establish a point-in-time snapshot. Full repository history, nested repositories, writable overlay reconciliation and unrestricted project execution remain outside this profile. Promote optional indexing, structural sharing or parallel readers only after measuring construction, invalidation, memory and exact output. [Several reader experiments lost](../evidence/development/read-ahead.md).

### Providers, trust and recovery · PRD sections 7–8

- The model sees a bounded projection of current evidence. Each provider has its own framing, continuation and identity constraints. Linux groups provider code into demand-paged sections. No sign-in or network request is needed for local source tools. Test the selected subscription and Bedrock account on approved tasks before relying on entitlement, latency, retention, billing or usage estimates. No autonomous paid comparison.
- [Managed restrictions](POLICY.md), dispatch checks, read-only project controls, [effect journals](RUNNER.md#lost-acknowledgement), [sessions](SESSIONS.md), [retention](RETENTION.md) and guarded exports cover the supported routes. A damaged or unresolved result cannot become verified by replay. Unknown effects can still require operator reconciliation. The broader grant protocol, a separate credential broker, complete recovery of arbitrary in-flight state, native durability across filesystems and systematic failure injection across all routes remain open.
- Only a tested execution profile can run project code. Native Apple Silicon, Intel macOS, Linux ARM64, Windows x64/ARM64 and WSL2 need their own host qualification. Cross-compilation, metadata checks, Wine and emulation are useful compatibility evidence. They do not provide native execution or isolation guarantees. [Bounded TLA+ checks](../formal/README.md) exercise specific safety rules and negative controls. The Rust implementation, OS, providers and kernels still require runtime tests.

## Gates C and D · Independent benefit and transfer

- Use the [Codex comparison plan](PILOT.md) with consent, two weeks of instrumented use, 24 tasks from at least six unrelated projects, equal rights and budgets, randomized order, blinded review and 14-day outcomes. The study tools can check registration, sample completeness, paired statistics and power assumptions. No completed field study, billing advantage, production quality improvement or general speedup is established.
- On named Linux and Apple Silicon machines, collect cold and warm startup, first evidence, first safe action, key-to-echo during sustained output, recovery, large history and memory under pressure. The target is at least 100 observations per latency condition and a 48-hour soak. Keep raw data, failures and uncertainty. Shorter Linux diagnostics cannot qualify other hosts.
- [Import recipes](RECIPES.md) and [local proposals](LEARNING.md) are narrow opt-in experiments. They confer no permission, have no idle spending and require separate review. Establish actual coverage, unsupported matches, maintenance costs, economic payback, fresh transfer and rollback before enabling anything by default.
- Host installation requires real exclusive control, exact fresh preimages and absences, journaled backups, postimage verification and interrupted-install reconciliation. Keep the current preview and export paths until an OS-specific implementation is independently validated. New providers, optional caches and scheduling policies need their own compatibility and regression evidence.

Use the [full release criteria](PRD.md#11-release-criteria-and-build-order) for numerical thresholds. Deployment is blocked by known false verification, unauthorized effects, lost work, restricted disclosure, stale publication or an unexplained charge.

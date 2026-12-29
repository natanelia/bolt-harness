# NymCode 5.0 implementation status

[NymCode source build and migration](BASH_INSTALL.md) · Historical unsigned preview 5.0.0-alpha.14 · [Master PRD, revision 3](PRD.md)

[Alpha.14 release checks](../evidence/alpha14/README.md) · [Bedrock setup](BEDROCK_START.md) · [Measurements from alpha.12](../evidence/alpha12/RESULTS.md)

**Gate B remains open.** NymCode can investigate a bug, carry a private draft through later turns and deliver an inert patch for review. The same checker accepts an external diff. A verified result applies to the recorded checks and revision. Independent grading, native host coverage, live model quality, provider costs and developer acceptance still limit release.

## What changed in alpha.14

**Connect from the composer.** Type `/login` to see `/openai` for ChatGPT and `/bedrock` for AWS. Select a suggestion or type the shortcut directly. Use `/login bedrock` to search existing AWS profiles, pick a region and model, and confirm AWS billing. IAM profiles work directly. A current AWS CLI v2 handles supported SSO, login and role profiles. A hidden prompt accepts a Bedrock API key. NymCode can remember the selection. Check `/login status` or disconnect with `/logout bedrock`.

**Keep control of your draft.** If you tried to send a question before connecting, `/edit` brings it back after sign-in. Review the text and send it when ready. Changing providers does not forward that question.

The [terminal exercise](../evidence/alpha14/README.md#sign-in) used temporary accounts and a local peer. Live AWS entitlements, SSO browser completion, model quality and charges remain unmeasured.

## What changed in alpha.12

**Pick a file while you type.** After connecting a model, choose **s · Sandboxed** in `/permissions`. Type `Compare shipping with @../billing/` and press Tab. Move to a filename and press Tab again. NymCode inserts the reference and waits for you to send it. [See the screens](../evidence/alpha12/access/README.md). The picker reads names locally. The selected model can receive permitted source when you send the request. The [selection model](../formal/path-completion/README.md) and [runtime tests](../evidence/alpha12/runtime/README.md) cover resize, cancellation and changes in access.

**Follow imports across folders.** [Sandboxed](TERMINAL_GOALS.md#work-across-folders) sits between Trusted and Full access. It works with private copies of eligible source, including permitted untracked files. On a configured Linux x86-64 guest, Python, JavaScript and TypeScript scripts can import files NymCode has opened from other folders. Missing inputs can block execution. `/review` shows the diff and `/export DIR` writes an inert patch. Neither checkout changes.

**Keep a conversation.** Use `/session new` to record future work and `/sessions` to find it again. `/session open 1` opens the first listed chat with fresh model context. The [upgrade exercise](../evidence/alpha12/upgrade/README.md) opened chats across both releases. Reopening a private draft did not grant permission to export it.

## What we measured in alpha.12

On the [same warm Linux machine](../evidence/alpha12/interactive/clocks.md), the editable prompt took 0.757 ms median and 1.436 ms p95. Relative to alpha.11, its median improved slightly, its p95 rose and median proportional memory fell from 1,836 to 1,760 KiB. During 100 separate 500 MiB floods [key echo](../evidence/alpha12/interactive/README.md) took 1.061 ms at p95.

The [offline comparison](../evidence/alpha12/RESULTS.md) measures client overhead. [Default grouped search](../evidence/alpha12/files/README.md) lost to warm Codex with four ripgrep workers on 8,192 files. NymCode’s parallel option split the 100 pairs evenly and had a slower p95. Direct ripgrep was faster than both. On eight excerpts from a 32 MiB file, NymCode finished before Codex in 99 of 100 pairs.

The [local cache trial](../evidence/alpha12/prefix/README.md) retained matching context across all 12 permission changes. Qwen reused 71.84% of all input tokens. Hosted provider cache behavior and pricing remain unmeasured.

**Model quality remains a separate problem.** In the [local Qwen experiment](../experiments/local/direct-reading/README.md#what-happened-on-the-18-untouched-pairs), a shortcut improved exact cited answers from 3 to 7 of 14 answerable questions but increased wrong or unsupported answers from 2 to 7. It stays experimental. An [earlier four-way trial](../experiments/local/full-view/README.md#independent-results) also failed to establish usable accuracy. A fast scripted result cannot predict a developer’s time to an accepted fix.

## What you can try

| Goal | Entry point | Current boundary |
| --- | --- | --- |
| Work across folders | In `nymcode`, choose `/permissions` → Sandboxed | [Private edits and follow-up](TERMINAL_GOALS.md#work-across-folders), offline scripts on Linux x86-64 and explicit `/export DIR`. No direct saves or host commands. |
| Investigate | `nymcode tui`, `nymcode chat`, `nymcode ask`, `nymcode files`, `nymcode search`, `nymcode read` | The local commands use no model. The agent can send approved excerpts to its selected provider. Citations identify inspected source. Their relevance still needs judgment. |
| [Add tools and advice](ADDONS.md) | [Skills](SKILLS.md), [Code Mode](CODE_MODE.md), [extensions](EXTENSIONS.md) and [MCP](MCP_CLIENT.md) | A bounded JavaScript subset composes reads. A trusted launcher can supply one pinned, read-only MCP call on Linux or macOS. The [recorded sessions](../evidence/alpha9/offline/README.md) cover investigation and repair. Tool output remains advisory. |
| Repair or change behavior | `nymcode fix` or `nymcode run --json` | Explicit source grants. Python, JavaScript and TypeScript function checks and registered test files require the [offline Linux x86-64 guest](RUNNER.md). A text contract checks bytes or file presence. |
| Check a proposed change | `nymcode check --patch` or `nymcode check --candidate` | Supply the same base, selection and contract. [Regrading](CONTRACTS.md#repair-under-additional-checks) can add cases without revising old expectations. No model required. |
| Review | `nymcode review`, `nymcode explain`, `nymcode revisions` | Inspect behavior, omissions, private diffs, obligations, interventions, usage and timing. Use [`/accept`, `/revise` or `/reject`](CONTRACTS.md#receipt-review-and-cost) for one confirmed decision on the displayed candidate. |
| Deliver | `nymcode export`, `nymcode verify-export`, `nymcode apply --preview` | Fresh destinations outside the project. `nymcode apply` supports previews only. [Trusted chat](TERMINAL_GOALS.md#direct-changes-in-trusted) can already save eligible existing files. `nymcode undo` produces a guarded inverse proposal. No commit, signing, push or PR. |
| Continue | `nymcode sessions`, `nymcode session`, `--from`, `--fork`, `--at` | Reopen references, continue a private patch or branch from an earlier attempt with fresh checks and authority. An unresolved effect blocks continuation. |
| Share local tools | [`nymcode mcp`](MCP_QUICKSTART.md) | The stdio server makes the selected inspection, private editing and checking tools available to another client. [Client trials](../evidence/alpha9/cli/mcp.jsonl) cover four cited answers and one configuration-only route. |
| Connect | `nymcode login`, `nymcode models`, `nymcode doctor` | [Direct ChatGPT](CHATGPT.md) works independently of the optional Codex adapter. [Bedrock](BEDROCK_START.md) and a local model socket have separate preview routes. A configured account, catalog access and inference access are distinct. [CPU model trials](../evidence/development/local/README.md) use synthetic TypeScript. |

## Gate A · Report to reviewed patch

| Evidence | Established | Still open |
| --- | --- | --- |
| [Stale-link fixture](../evidence/alpha12/lanes/README.md) and [three delivery paths](../formal/README.md) | Scripted, attached and external patch paths share a checker. Clearing every link violates the surviving connection. Protected inputs, incomplete results and wrong revisions have negative controls. | Repeat the full positive and negative set on each release candidate. Retain the actual model route, environment, failed attempts and human review record for a field deployment. |
| [Checkout repair](../evidence/alpha12/pricing/README.md) | The agent used all four add-ons. A model-free checker reproduced the result. Two patches passed 4/4 tests and scored 18/18 and 16/18 against additional examples. | Decisions were scripted and the extra examples were already known. Live performance, independent unseen cases and human acceptance remain open. |
| [CPython report](../evidence/development/cpython/README.md) | The private repair went from 10/16 to 16/16. An external Codex patch passed the same 16 examples. | These are selected examples on one module. They do not establish compatibility with the complete upstream suite. |
| [camelcase issue 119](../evidence/development/camelcase/README.md) | A 22/22 initial result became 22/32 with more examples. [Another repair](../evidence/development/extended-fork.json) restored 32/32 without rewriting the original. | Added examples are development evidence. Separate unseen grading and independent review are required for a qualified success. |
| [Timing and memory](RUNTIME.md) | Receipts separate intervals, decision gaps, first eligible candidate and known or unknown usage. [Paired regressions](../evidence/development/early-rejection.md) and [one-edit retry ordering](../evidence/development/retry-first.md) count avoided and added guest launches. | Authenticate, measure and reconcile actual endpoint usage. Count review time, retries, idle waits, abandoned work, maintenance and delayed regressions in end-to-end comparisons. |

## Gate B · Runtime, agent and authority

### Decisions and interaction · PRD sections 1–3

- `nymcode explain` exposes source observations, the obligation for each check and its origin, preserved neighbors, evidence references, authority and open human judgment. Changing a selected file invalidates dependent facts. A negative search covers the whole selected scope. New tasks revalidate the boundary. General shared in-flight work across subscribers and narrower check reuse remain unproved.
- [Exact spans and grouped reads](FILE_TOOLS.md), atomic private edit batches, explicit creation or removal grants, deterministic recipes and frozen regression groups are implemented. A stale span cannot authorize a write. A required source contradiction can stop a check early. Only complete passing evidence qualifies. Broader tool presentations, richer language-aware inspection, hidden external grading, legitimate test migrations and flake exceptions need independent development.
- A developer can [answer one missing expectation](CONTRACTS.md#answer-one-missing-expectation) in chat or on the CLI. The answer binds to the reviewed file and is tracked separately in the receipt. Multiple open expectations require an updated contract. Performance and visual acceptance, broader compatibility rules and dialogue for underspecified requests remain incomplete.
- The native editor supports incremental rendering, normal scrollback, bounded multiline paste, grapheme movement, cancellation, editable failed submissions, `/why`, `/help-level` and `/forget`. `/resume`, `/fork` and `/rewind` operate on private work. A verified patch can be held while a requested explanation is produced. Arbitrary later explorations need an explicit child task. Test real SSH connections, screen readers and native console behavior under load.
- The bounded CLI has versioned JSON events, outcome precedence, `-p`, `--print` and [bare mode](POLICY.md). In alpha.8, [Ctrl-C with a stalled JSON reader](../evidence/alpha8/terminal/README.md#when-the-client-stops-reading) saved a cancelled receipt but exited 5. The [alpha.9 correction](../experiments/terminal/delivery/README.md) gives explicit cancellation priority over a stalled reader. History pages carry watermarks. General multi-client delivery, lag recovery and backpressure across every display path remain open.

### Scheduling, memory and source · PRD sections 4–6

- One foreground process owns a task. The [timing trace](RUNTIME.md) records measured host intervals and available guest measurements. Optional launchers reuse a stopped outer container under explicit controls. A fresh guest runs each check. No general speculation or idle worker pool is enabled. A fully separated reducer, fairness across sessions, cancellation under every form of stalled I/O and actual dependency graphs for concurrent dispatch remain open.
- Bounded source windows, provider frames, dual-stream diagnostics, [memory admission](RUNTIME.md#shared-memory-admission), loss reporting and platform-specific counter support are present. The shared admission pool limits participating controllers. The PRD's owned-byte envelope, aggregate descendant limits on every host and external inference memory have not been established. Treat process counters, guest counters and aggregate host peaks separately.
- A [names-only listing](FILE_TOOLS.md#find-a-file-by-name) checks file membership without reading contents. The [live reader](FILE_TOOLS.md#read-distant-lines-without-a-model) checks exact content and membership again before disclosure. Private edits use sealed selections independent of Git's index and refs. A live scan cannot establish a point-in-time snapshot. Full repository history, nested repositories, writable overlay reconciliation and unrestricted project execution remain outside this profile. Promote optional indexing, structural sharing or parallel readers only after measuring construction, invalidation, memory and exact output. [Several reader experiments lost](../evidence/development/read-ahead.md).

### Providers, trust and recovery · PRD sections 7–8

- `nymcode mcp` exposes the harness [to other CLIs over stdio](MCP_QUICKSTART.md). As a client NymCode binds one fixed call to an external profile and a fresh socket pair. A [reference launcher](../integrations/addons/library/README.md) can pair `ask` or `chat` with one reviewed local rule. The [offline checks](../scripts/check_mcp_client.py) exercise inventory drift, permission loss, replay and missing acknowledgements. Native Windows client transport, general-purpose MCP discovery, arbitrary extension runtimes and remote brokered services remain outside this preview.
- The model sees a bounded projection of current evidence. Each provider has its own framing, continuation and identity constraints. Linux groups provider code into demand-paged sections. No sign-in or network request is needed for local source tools. Test the selected subscription and Bedrock account on approved tasks before relying on entitlement, latency, retention, billing or usage estimates. No autonomous paid comparison.
- [Managed restrictions](POLICY.md), dispatch checks, read-only project controls, [effect journals](RUNNER.md#lost-acknowledgement), [sessions](SESSIONS.md), [retention](RETENTION.md) and guarded exports cover the supported routes. A damaged or unresolved result cannot become verified by replay. Unknown effects can still require operator reconciliation. The broader grant protocol, a separate credential broker, complete recovery of arbitrary in-flight state, native durability across filesystems and systematic failure injection across all routes remain open.
- Only a tested execution profile can run project code. Native Apple Silicon, Intel macOS, Linux ARM64, Windows x64/ARM64 and WSL2 need their own host qualification. Cross-compilation, metadata checks, Wine and emulation are useful compatibility evidence. They do not provide native execution or isolation guarantees. [Bounded TLA+ checks](../formal/README.md) exercise specific safety rules and negative controls. The Rust implementation, OS, providers and kernels still require runtime tests.

## Gates C and D · Independent benefit and transfer

- Use the [preregistered CLI comparison plan](PILOT.md) with consent, two weeks of instrumented use, 24 tasks from at least six unrelated projects, equal rights and budgets, randomized order, blinded review and 14-day outcomes. The study tools can check registration, sample completeness, paired statistics and power assumptions. No completed field study, billing advantage, production quality improvement or general speedup is established.
- On named Linux and Apple Silicon machines, collect cold and warm startup, first evidence, first safe action, key-to-echo during sustained output, recovery, large history and memory under pressure. The target is at least 100 observations per latency condition and a 48-hour soak. Keep raw data, failures and uncertainty. Shorter Linux diagnostics cannot qualify other hosts.
- [Import recipes](RECIPES.md) and [local proposals](LEARNING.md) are narrow opt-in experiments. They confer no permission, have no idle spending and require separate review. Establish actual coverage, unsupported matches, maintenance costs, economic payback, fresh transfer and rollback before enabling anything by default.
- Publishing a previously exported patch with `nymcode apply` requires exclusive control, fresh preimages and absence checks, journaled backups, postimage verification and interrupted-install reconciliation. Keep this path preview-only until each OS implementation is independently validated. New providers, optional caches and scheduling policies need their own compatibility and regression evidence.

Use the [full release criteria](PRD.md#11-release-criteria-and-build-order) for numerical thresholds. Deployment is blocked by known false verification, unauthorized effects, lost work, restricted disclosure, stale publication or an unexplained charge.

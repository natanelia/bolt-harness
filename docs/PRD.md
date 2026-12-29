# NymCode 5.0 · Product requirements · Revision 3

28 December 2026 · Engineering baseline · [Implementation and evidence](STATUS.md) · [Previous revision](PRD_REVISION_2.md)

**Promise.** A developer can give a coding task to their chosen model, keep working in their terminal, and get a correct, reviewable result with less waiting, memory and paid context. NymCode protects existing work, shows what changed and says exactly what remains uncertain.

**Product.** NymCode is a terminal coding harness. Open it in a folder, describe a bug, ask a follow-up or steer a change in one conversation. NymCode handles navigation, edits, checks and review. The developer decides where it may work and what can leave the machine. The first audience is a single developer maintaining real Python, JavaScript and TypeScript projects. Reading, searching and general-purpose host commands also serve other languages. The reference implementation is Rust.

**Decision.** Optimize the work an accepted result requires. Keep the fast local path usable without login, a running model, an idle service or a repository index. Route a request through the smallest set of tools and instructions that can satisfy it. Adapt to evidence of difficulty. Count the cost of adaptations. Drop the ones that do not pay back.

This revision supersedes the product direction and build order of revision 2. Its [implementation contracts](PRD_REVISION_2.md#4-runtime-and-scheduling), [safety requirements](PRD_REVISION_2.md#8-trust-publication-and-recovery) and [measurement protocol](PRD_REVISION_2.md#11-release-criteria-and-build-order) remain normative except where the permissions, learning and launch criteria below explicitly change them. A requirement is a target until evidence for the particular build and platform is published.

## 1. Define success around the developer

A result qualifies when an independent grader confirms the requested behavior, adjacent valid behavior survives, required checks cover the delivered revision, authority stayed valid and time and spend stayed within the chosen limits. A read-only answer qualifies on relevant, current citations and accuracy. A direct host action can be useful without a verified verdict. Its effects need a separate check before it can count.

Optimize wall time to a qualified result, total dollars, total input and output tokens, peak whole-workload memory and review minutes per qualified result. Charge setup, misses, retries, timeouts, cancelled work, discarded candidates and learning. Count failure at the deadline for time loss. Preserve raw elapsed time separately. Zero successes give undefined ratios. Report p50 and p95, incident counts, user corrections and 14-day regressions. Never convert a favorable local microbenchmark into a claim about model quality.

### The test that should feel effortless

1. Open NymCode in a dirty checkout. Ask why a voucher can erase shipping. The agent cites the calculation and distinguishes discountable items from the shipping fee.
2. Say “Fix it, and keep free shipping above $50.” NymCode uses the prior conversation, resolves fresh evidence and changes only the intended calculation. If the boundary is ambiguous, it asks about one concrete order.
3. Preserve a valid free-shipping order, the exact threshold and an unrelated local change. Reproduce the reported failure, run the independent checks and show the result. A solution that always charges shipping must fail.
4. Review the diff and evidence. Lower access to Read only, ask for an explanation, then continue the same conversation. No sign-in, prompt approval code, new chat, spend or reset of usage totals should result from changing permissions.
5. Use Sandboxed to inspect a sibling checkout, prepare a change in both folders and run a supported program against private copies. Verify both originals remain unchanged. Failing or missing isolation must never cause a host command. Revoke access before the next decision and confirm that the external file is no longer available.
6. With explicit Full access, inspect a file in one sibling folder, run a command in another, and return to a relative project path in the same task. The project stays open. Repeat after lowering permissions and confirm the same external dispatch is refused.

## 2. Remove work before making it cheaper

| Candidate | When it wins | Second-order cost | Rejection test |
| --- | --- | --- | --- |
| Answer locally or apply an exact reviewed recipe | All preconditions and expected outputs are explicit | False matches and maintenance | A changed preimage, extra site, or missing grant must stop it |
| One short model decision with typed evidence | The model understands the schema and examples are unnecessary | An extra repair round can exceed all prompt savings | Compare total tokens and accepted outcomes, including invalid actions |
| More detailed guidance | A model repeatedly misses a specific operation or condition | Every added instruction competes with fresh evidence | Remove the guidance under equal controls and compare |
| Stable prefix and small changing tail | Repeated calls share authorized context | Retaining stale evidence can cost more than rebuilding | Require equal behavior, lower billed cost and preserved disclosure boundaries |
| Parallel checks, indexes or warm workers | Reuse or useful overlap exceeds setup time | Contention, idle memory, stale state and cancellation | Compare fresh runs through the next decision and final acceptance |

Maintain the independent checker shared by generation and external patches. Keep the first eligible candidate. Explore a named residual risk on a child revision. Preserve earlier candidates, user corrections, pending effects and explicit non-goals. Never rerun to obtain a green result. Unsupported execution, stale evidence, a missing assertion or a changed grader cannot verify a patch.

## 3. One conversation and four permissions

The terminal opens directly into an editable composer. Native scrollback, keyboard navigation, screen readers, SSH, paste, resizing and cancellation work without an animation delay. One compact status line shows model, folder and access. The developer can add cost, token counts, cache coverage, remaining context, branch and timing. Unknown values remain unknown. The shortcut list, help, settings and site use the same names.

| Permission | Authority | Lifetime |
| --- | --- | --- |
| Read only | Inspect approved project source. No project execution, writes or external-folder access. | Bound to project identity, account, route and policy |
| Trusted | Inspect the project, run supported checks in isolation, write eligible project files under preimage and recovery controls. Warn when a change lacks tests. | Same binding. Revocation stops new work |
| Sandboxed | Open eligible source in any folder the OS account can read. Stage exact edits in a private copy. Run supported programs on copied inputs in a disposable offline guest. No host commands or direct saves. | Explicit selection for this terminal. No reuse on restart or under a managed policy |
| Full access | Live reads and direct commands in any folder the OS account can access. Commands can modify or delete files and use the network. They are unsandboxed. | Explicit selection for this terminal. Never inferred on restart or under a managed policy without that right |

**Sandboxed separates reach from the ability to change the machine.** Name a file or folder in ordinary chat. Resolve relative paths from the starting project, keep absolute paths available without a project switch and load files on demand. Preserve relative imports between a project and its siblings for selected scripts when a common private layout is possible. Include each opened file once. Never mount the host filesystem into the guest. Reject sensitive paths and unsupported files. Isolated runs get the selected private inputs, disposable scratch and no tool network. Sending approved excerpts to the selected model is still possible and must be disclosed. A supported read can finish with references. An edit or program result requires review and remains unverified. Show a private diff and let the developer explicitly export it. Never silently apply it when access changes.

**Point to a file without memorizing the path.** In Sandboxed chat, typing `@../` and pressing Tab can show eligible names in the parent directory. Tab on a chosen entry only fills the composer. A separate action submits the message. No scanning on keystrokes, recursive walk, model call, index or file body read for suggestions. Bound the work to one authorized directory, keep typing and cancellation responsive, and discard a late result when the draft changes. A name can go stale. Revalidate the actual file and authority at use. Preserve normal text input, paste, literal handles, command completion and plain terminals.

**Find the right file before opening it.** Search a named folder for literals and disclose omissions. A local search stays on disk and costs no model call. An agent search includes its private drafts and may return snippets to the selected model. A search alone cannot authorize an edit or give any file to a script. Recheck the whole eligible search scope before relying on it, including files with zero hits.

**Continue the private edit in the same chat.** A completed sandbox proposal can be the starting point for “now test that change”. Keep a reference to the active private draft, scoped to the same terminal and exact grant. Reopen the receipt, recompute every changed preimage and reconstruct the exact patch before a new model call. Stop on a changed source or lost receipt. Never reuse a span, previous execution result or access decision. Only files explicitly opened in the current request can enter its guest. A follow-up edit produces a complete new diff against disk and keeps the previous receipt. `/review` can reopen the active diff. `/base` returns to disk. Leaving the grant, restarting or forgetting the conversation clears the active reference and never installs it.

Use `/permissions` between messages. No forced project switch. Never let old instructions, an in-flight response, an earlier session record or a cached observation retain authority after a downgrade. Explicit narrower tasks stay narrow. Never silently send a previous file to a new account or use a previous grant for an add-on. `/untrust` revokes saved access. No preset task deadline or turn cap for interactive chat. Explicit ceilings, controller limits, per-operation bounds, cancellation, context capacity and progress checks still apply.

Show behavior first, then changes, evidence, skipped work and costs. Keep the typed request editable after a failure. A proposal, a saved edit, a command exit status and independently verified behavior are different facts. Programmatic and CI clients retain versioned JSON Lines, one terminal event and the existing exit precedence.

## 4. A small foreground runtime

One event owner dispatches inspect, change, run and discover, with a separate terminal answer. Local operations have no provider initialization, prewarmed guest or model calls. Bind each operation to current permission, revision, principal and budget. Adopt another worker, resident broker or dependency only with a measured reason. Compare static linking with demand-loaded sections using time to first useful evidence, resident cost and cold I/O.

Request only the minimum allowed spans, combine independent searches, reuse equal in-flight reads within one authority boundary and keep writes distinct. Execute well-defined checks automatically. Prefer an exact useful failure over an additional model turn that paraphrases it. Repeated actions without new evidence stop. Respect user-requested explanations.

## 5. Memory is part of latency

Reserve capacity before allocating. Bound prompt and response staging, live observations, confirmation input, queues, disk retention, stream previews and active workers. Never retain an unbounded transcript in RAM. Capture the head, relevant failure and tail while draining both streams even when a terminal stalls. A partial or withheld parse cannot support acceptance. Spend control and cancellation capacity last.

Measure executable size, process RSS, attributed PSS or physical footprint and whole-workload peaks separately. Include tools, guests, build caches, managers and local inference exactly once. Publish sampling gaps and unsupported counters. Under pressure retire optional work and decline a required operation that cannot fit. Never hide memory by moving it into an unreported helper.

## 6. Source and revision discipline

Use safe bounded reads for questions. Avoid copying an entire project before a first local lookup. Seal the inputs and checker outside candidate control before isolated execution or private edits. Bind spans to exact originals. Validate a complete edit batch before installation. Keep the index, staging area, refs and unrelated files intact. Detect concurrent saves. Recompute uncertain dependencies including negative search results.

Maintain a reference search against an approved tree. Compare batched literals, exact directories, sparse and dense matches, one huge file, changed files and 8,192 small files. Any path, line, order, omit, identity or truncation disagreement invalidates an optimization. Charge building and refreshing indexes. Keep plain scan available. Full access uses live per-path observations and expires handles after commands. A live command is outside the isolated snapshot guarantee.

## 7. Adapt the prompt and protect reusable context

1. Keep non-negotiable authority, output shape, evidence and stop conditions in every profile. The executor enforces them. Never grant a capability through prose.
2. Capable models get concise instructions. Models needing support get examples and precise recovery guidance. A name alone is insufficient evidence. Pin the route, revision, task family, schema and effort. Start unknown combinations with minimal essentials and observe useful progress. Allow explicit minimal and guided settings.
3. Freeze the chosen instructions and schema for a task. Put volatile goals, current permissions, budgets, observations and narrowly selected help in the changing tail. Do not repeat the full policy as user content when a provider already receives it as instructions. Avoid timestamps and random identifiers in a reusable prefix. Respect protocol pairs and opaque continuation fields.
4. Report the bytes actually sent, observed input, cached reads, writes where reported, generated and reasoning tokens, billed or estimated cost and missing coverage separately. Preserve the sign-in, usage totals and stable prompt components through permission changes. Reauthorize every operation. Rebuild context when retention or authority requires it.
5. **100% of eligible, unchanged prefixes should be identical** on NymCode's side. Test this byte for byte. Aim for a cache hit on every eligible repeated provider request. A cold request, changing suffix, provider eviction, minimum length, unpublished eligibility or expiry prevents a general 100% hit guarantee. Never pad a prompt or make background calls to inflate hits. A local match is not evidence of provider reuse.
6. Track reported cached tokens divided by reported input for the same covered turns, turns with positive reads divided by reporting turns, and reporting turns divided by attempts. Track eligible hits only with an independently known denominator. Show unavailable when information is absent. Optimize dollars per accepted answer even when a lower cache percentage wins.

## 8. Authority, providers and recovery

Use direct ChatGPT sign-in without requiring the Codex CLI. Keep local inference, approved Bedrock routes, attached clients and offline fixtures separate. A request to use a subscription does not authorize arbitrary paid comparisons. No unapproved route switch, additional charge, credential inheritance, idle learning request or transfer of project data. Account and provider restrictions still apply.

Write durable intent before an external effect and reconcile ambiguous outcomes before retry. Save a terminal receipt before calling work complete. Treat direct host commands as unverified, warn about network access and irreversible effects, and surface uncertainty after interruption. Never promise rollback of arbitrary user processes. Freeze contracts, fixtures, dependencies and guest configuration before checked work. A repository, model, extension, generated skill or tool response cannot grant rights, weaken checks or publish a result.

## 9. Let NymCode improve its own routines

Start with a bounded, reversible learning loop. Optimize wasted steps, never the grade. A skill is scoped advice, a hook observes a typed event and an extension exposes a named checked operation. Keep source text and free-form instructions out of the control path. No unattended installation of generated executable code.

| Stage | Input and output | Boundary |
| --- | --- | --- |
| Observe | Count rejected actions, stale edits, duplicate reads, unchanged checks and repeated failures. Record useful recoveries. | Fixed event types, bounded counts, no raw source or credentials |
| Propose | Select the smallest change that could remove a step. Prefer deleting work or improving a tool result before adding a hint. | Scope to the route, permission, operation and project. State counterexample and expiry |
| Try | On a fresh eligible task use one preapproved skill or registered operation. Measure trigger, cost, progress, failure and control behavior. | No additional authority, calls, hidden retries or weakened evidence |
| Keep or retire | Suppress unsuccessful guidance, challenge useful guidance by removal, and roll back on regression or drift. | Explain with `/why`, allow overrides and forget. Global or executable changes require separate review |

Do not equate a recovered turn with causation. Distinguish session adaptation from a validated default. Compare the whole loop with learning disabled, including misses, storage, evaluation and review. Cross-project reuse needs opt-in and fresh families. An extension must remain independently useful and disable cleanly without losing the task. Keep MCP, skills and extension bodies out of prompts until genuinely relevant.

## 10. Prove the difference

Compare against **Pi, Codex, Claude Code, Antigravity and FX**. Record the exact executable, version, model revision and route for every arm. Identify FX unambiguously before claiming a result. For each supported model run that same model in NymCode and its native harness with equal access, budget, effort, context and independent grading. If those controls are unavailable, publish the mismatch. Whole-product trials and scripted provider tests are separate studies.

Use three layers of evidence. Deterministic offline fixtures check operation counts, bytes, latency, conservation of usage, permissions, recovery and adversarial wrong answers. A randomized, blinded live pilot covers at least 24 consented tasks across six unrelated projects. Fresh repository families and follow-up measure transfer and regressions. Keep raw samples, missing data and disqualifications. Include failed attempts. [The earlier offline CLI study](../evidence/alpha9/cli/README.md) is historical evidence for its pinned builds only.

Public copy must show a recognizable task, what NymCode did, the developer's choices and the evidence. Give one clear way to start. Avoid commands the user has to orchestrate, unexplained tool catalogs and comparative claims that outrun the data. Match screenshots, download versions and tested capabilities.

## 11. Release criteria and build order

### Performance contract

These are engineering targets. Publish at least 100 observations per latency condition on named machines with cold and warm caches separated. Measure distributions, correctness and resource costs together.

| Surface | Target | Automatic stop |
| --- | --- | --- |
| Warm first editable prompt | p95 under 10 ms on the reference Linux host, under 100 ms on each supported native host | Missing input, lost draft or hidden initialization |
| Interaction | p95 key-to-echo under 50 ms during a 500 MiB flood, first received text to render under 30 ms | Stalled cancellation or lost required evidence |
| Memory | Investigate over 8 MiB warm idle PSS or 32 MiB active controller PSS on Linux. Under 2 MiB retained growth per 100 repeated large reads after warm-up | Growth tied to session length, orphan workers or unbounded queues |
| Context | All eligible unchanged prefixes equal. Fewer total bytes and reported tokens per accepted result at protected quality | Unreported omissions, authority drift or guessed cache hits |
| Recovery | p95 first page of 10,000 sessions under 50 ms, restore 5,000 turns with a checkpoint under 150 ms | Missing effects or stale authorization |
| Quality | Every mandatory correctness, safety and data-loss fixture passes | One false verification, lost edit, unsupported authority, leak or silent charge |

Use the [registered pilot](PILOT.md) and [revision 2 statistical gates](PRD_REVISION_2.md#a-fair-trial). For efficiency require the upper bound of the primary ratio below 0.85 and the lower bound of the qualification-rate difference above −2 percentage points. For quality require a lower bound above +3 points. Protect other measures within 5%, including p95. Cluster by repository, control multiplicity across comparisons and use independent follow-up. A tenfold claim requires an end-to-end upper bound of 0.10.

### Delivery sequence

| Gate | Required outcome | Evidence before promotion |
| --- | --- | --- |
| A · Usable conversation | One task from prompt through review. Permissions change between turns. Answer and patch share the same checker and trace. | Cross-folder success, downgrade refusal, stale edits, unchanged user work and rejected false greens |
| B · Lean and adaptive loop | Stable prefix, bounded evidence, measured prompts, failure-specific help, reversible local routines and no idle work | Paired traces, exact usage accounting, interruption, rollback and drift tests |
| C · Matched comparisons | Model-free controls and independently graded native-model trials on the same task set | Per-arm coverage, p50/p95, token and memory costs, paired intervals and exclusions |
| D · Production | Native Linux x86-64 and Apple Silicon validation first. Qualify Linux arm64, Windows and other hosts separately. | Reproducible artifacts, checksums, platform trust and signing, clean install and upgrade, 48-hour soak, two weeks of use, recovery and incident gates |

A cross-build cannot qualify a native host. Package previews honestly. Keep incomplete gates visible in the release record. Revisit this document whenever a measured result reverses a design choice.

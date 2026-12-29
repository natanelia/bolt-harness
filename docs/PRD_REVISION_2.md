# NymCode 5.0 · Master PRD · Revision 2

20 December 2026 · Decision draft · Replaces the first v5 design

**Product promise.** Deliver a correct, reviewable result within a chosen time, memory and spending budget. Preserve the developer’s existing work. State what was checked and what remains uncertain.

**Change of direction.** Start with one complete, timed path from a reported failure to an accepted patch. Give nymcode check and nymcode fix the same independent checker. My previous checker-first plan could validate a patch without ever revealing where the agent lost time generating it. Build the checker as a reusable part of this first experiment.

**The bet.** NymCode should remember which decisions are settled. Keep the answer, its scope, its dependencies and what would invalidate it. Reopen only the questions that a change affects. If the dependency boundary is uncertain, recompute. Apply separate rules to source reads, test results, model context, user intent and authority.

|Assumption to challenge|Revision 2 decision|When to reconsider|
|---|---|---|
|Verification dominates|Time the entire path, including review and failed attempts.|Ship the checker alone if review improves but owning the loop adds little.|
|Every question needs a private workspace|Inspect approved data first. Freeze a private base before changing files or running repository code.|A sensitive or consistency-critical task may require a snapshot before any read.|
|Four tools and terse prompts suit every model|Keep four internal operations. Compare shell-only, structured and provider-native interfaces under equal controls.|Select by measured behavior, model revision, budget and task family.|
|Start every useful check early|Overlap the smallest decisive check while reserving memory for foreground work.|Serialize on contention, stale results or a slower path to the next decision.|
|Passing tests mean the agent should stop|Retain the first eligible patch. Stop only when the requested scope is satisfied.|Continue for a named open risk or a requested explanation.|
|Every repeated lesson deserves a skill|Try deleting work, returning better data or using a checked operation.|Add guidance only after fresh runs show a net benefit.|

**Where 10× is plausible.** A recurring task costs 100 seconds. A guarded local operation takes four seconds including checks. If it handles 95% of future requests correctly and the rest still take 100 seconds, the average is 8.8 seconds before routing and maintenance. Just two extra seconds per task erase the 10× win. Target recurring migrations and known fixes first. Charge unsuccessful matches and measure actual coverage. This is an illustration.

**Launch scope.** Single developer, Rust CLI, TypeScript/JavaScript and Python maintenance and investigation. Linux x86-64 and Apple Silicon hosts with a separately verified Linux guest profile. Linux arm64, WSL2 and native macOS builds require their own validation. Begin with a fake service and one user-selected, approved metered endpoint. Add a local model route for comparison. Broad integrations, hosted workers, automatic publication and agent teams are outside the first release.

**Status.** Sections 1–3 cover product behavior. Sections 4–8 define implementation contracts. Sections 9–11 cover learning, experiments and delivery. Section 10 reports local measurements. All other numbers are design targets, examples or findings attributed to external studies.

## 1. Define success before choosing a workflow

Count wall time and total spending per independently accepted result. Charge retry, abandoned, background, verification and learning costs. Record human review time separately. Include timeouts. Safety, correctness and memory limits constrain every optimization.

### An example

“Deleting lane B must remove stale connections without changing my previous map snapshot.” An illustrative terminal result follows.

```text
Verified for the agreed scope     private patch 18     checkout untouched
Before     AB AC BA → remove B → AB AC       stale AB
After      AB AC BA → remove B → AC          previous snapshot unchanged
Boundary   remove nothing → graph unchanged
Required   reproducer passed · 43 regression checks passed · no new skips
Next       review diff · export patch · inspect evidence
```

A patch that clears every link can satisfy a weak “B is gone” test. The surviving AC exposes it. A witness is a concrete example that distinguishes competing behaviors. If the expected answer is missing, ask one question about that example. Agreement among generated patches cannot supply the answer.

|Intent|Cheapest sound starting point|Exit condition|
|---|---|---|
|Locate or explain|Read bounded, permitted source spans. No project code execution.|Versioned references and explicit uncertainty. Recheck relevant inputs before claiming currency.|
|Repeat an approved operation|Match an explicit request to an exact recipe. Revalidate every precondition and grant.|Checked artifact. Zero model calls if the operation is fully specified.|
|Fix a bug|Reproduce the reported failure. Preserve one adjacent valid behavior.|Same meaningful assertion fails before and passes after. Required regressions pass.|
|Add behavior or refactor|Pin examples, compatibility and preservation rules.|Boundary and equivalence checks as appropriate. Product judgment is explicit.|
|Performance or visual work|Freeze workload, environment, or user journey first.|Paired timings with equal output, or rendered evidence and required human judgment.|

## 2. Remove work before accelerating it

Represent each obligation as {id, origin, criterion, scope, inputs, verifier, state, evidence_refs}. An obligation is a claim that needs evidence. Its state is open, running, supported, contradicted, stale or unavailable. An absence claim also depends on the entire directory or search scope. Changing one file can invalidate “no other callers exist.”

```text
on event
    update task, private revision and external effect independently
    revoke invalid grants and invalidate affected observations
    if cancelled, uncertain effect or exhausted budget → settle safely
    if requested outcome is fully supported → render or explain as requested
    if a known approved operation settles the next question → run it
    if a useful independent check fits the limits → overlap it
    if judgment is needed → buy one model decision
    if waiting for a result → wait on an event
    otherwise → report the missing input or unfinished obligation
```

- Read once. Share an in-flight pure lookup only across equal principal, policy, revision, operation and arguments. A cancellation drops that subscriber. Stop production when no subscribers remain. Never merge writes or intentional repetitions based on text similarity.
- Ask once. Combine independent literal searches on one snapshot when match semantics agree. Keep each result set and limit distinct. Do not batch a second query that depends on the first answer.
- Edit once. Ask for a precise span or a constrained transformation. Expand locally, preview impact and validate the whole batch before installing a private revision. Seal shell-produced changes only after all writers have stopped, even on command failure.
- Finish once. Permit one change, one focused check and one required check group per bounded request. Return a useful failure immediately. Render a mechanical completion directly if all requested work is supported. Preserve any explanation, ambiguity or review the user needs.

Retain the first eligible candidate. Explore a residual risk on a child revision with its own allowance. If later work breaks a guarantee, keep the earlier patch available with a reason for the change. Recheck intent, policy, revision, external effects and evidence before selecting it. Never silently revert user steering.

In offline evaluation, grade intermediate candidates without exposing hidden results. Track first correct patch, final delivery, cost after correctness, repairs and regressions. A stop-only policy can be tested against recorded prefixes if all relevant state is preserved. A different tool response, prompt or workspace requires fresh trajectories.

## 3. Product surface and edit contract

|Surface|Contract|
|---|---|
|`nymcode check --base <snapshot> --patch <file> --contract <id>`|Run the independent checker without a model. Accept a diff from any editor. Reject paths outside the declared base. Report unsupported patch forms.|
|`nymcode ask`, `nymcode fix`, `nymcode run --json`|Read-only investigation, interactive change or bounded non-interactive task. Show the chosen account, exposure, sandbox, cost ceiling, acceptance scope and included paths before execution.|
|`nymcode review <id>`, `nymcode explain <id>`|Show behavior changes first, then diff, skipped checks, evidence freshness, intervention reasons and actual cost. Expand to sanitized output on demand.|
|`nymcode export <id>`, `nymcode apply <id>`|Export an inert patch by default. Apply only under the host publication contract in section 8. Never imply a commit or push.|
|`/stop`, `/resume`, `/fork`, `/rewind`|Stop new work, recover a task, fork a private revision or select an earlier private revision. Record unresolved external effects on every branch.|
|`/why`, `/help-level` (auto, minimal, guided), `/forget`|Show the cause and expected cost of added help. Override optional help only. Forget learned local suggestions and revoke future use.|
|`nymcode doctor`, `nymcode doctor --live`|Local readiness without network by default. Separately authorized probes for endpoints and sandbox fixtures, with time limits and distinct unknown states.|
|`nymcode learn propose`, `nymcode learn compare`, `nymcode learn revert`|Produce, evaluate and reverse a scoped change. No automatic provider spend or repository writes from idle time.|

Preserve native scrollback, SSH, keyboard interrupt, selection and screen-reader access. Coalesce later updates, detach slow clients and keep failed submissions editable. Saving drafts follows the retention policy.

**Terminal outcome, in priority order.** Unresolved effect or inconsistent recovery (blocked, exit 6), cancellation (130), confirmed required failure (1), blocking policy or isolation (2), budget or context (3), provider or network (4), useful but incomplete artifact (partial, 5), verified for this exact contract or answered read-only (0). Record all reasons. A missing required fixture with an otherwise useful patch is partial. An unestablished execution boundary always blocks execution. Model prose cannot upgrade a verdict.

Emit versioned JSON Lines and a single terminal event on normal completion. Missing terminal event means unknown. CI change jobs require verified. -p and --print use the bounded runner. --bare keeps managed policy and explicitly supplied trusted inputs only. No flag can convert a denial into authority.

### One internal interface, multiple model presentations

|Operation|Inputs|Output and limits|
|---|---|---|
|`inspect`|Query, path, symbol, range or prior result handle, plus revision and byte budget|Parallel read-only lookup, exact edit spans and source identity. Optional symbol lookup or focused repository map on demand.|
|`change`|Base revision, bounded list of exact replacements or file operations, optional named check and stop condition|All edits validated before creating a new private revision. Return the new revision and first useful check result, or a conflict with fresh context.|
|`run`|Registered check or isolated command, timeout, output budget|Separate command status, original exit code, duration, changed-path manifest and diagnostic preview. Shell output never sets the task verdict.|
|`discover`|Name or short intent, optional detail handle|Fetch one permitted tool, repository rule, command or skill description. Invocation returns through the same authorization boundary.|

A structured request can reference a session-scoped span without repeating its contents. The handle resolves to an immutable revision, path identity, byte bounds, original bytes and authorization scope. Never match by approximate text, indentation repair, timestamp or a short hash alone.

```json
{
  "op": "change",
  "base": "working-17",
  "edits": [{"span": "filter-8", "replace": "!gone.has(from) && !gone.has(to)"}],
  "check": "remove-link",
  "on_pass": "required"
}
```

A conflict returns a fresh permitted excerpt with no writes or checks. An applied edit followed by a failed check returns the candidate, exact failing case, relevant source span and result handle together. Every step has its own reauthorization, reservation and event. No model-authored host script, unbounded loop, implicit formatter or weakened check set.

### One example can describe a thousand edits

For a repetitive change, start from one accepted before/after example. The model may propose a registered operation such as redirecting an absolute import. A deterministic matcher enumerates the full authorized scope, then returns counts, representative edits, protected files, near misses and unsupported cases. The user or an existing exact grant approves the scope. Bind the operation to the base, matcher version and the complete set of intended sites. An unexpected match, unsupported construct or changed preimage stops the entire operation.

Model the rule once. Materialize the diff locally. The full diff remains available to the reviewer. Test comments, strings, shadowed symbols, aliases, generated code, namespace collisions, line endings and files that must remain unchanged. The checker independently confirms the intended transformation and runs the project checks. Syntax equality alone cannot verify behavior. Compare against a short expert-provided codemod, an existing refactoring tool and a normal agent with shell access. If they perform equally well, reuse the existing tool.

### Verification contract

1. Freeze the contract, checker, expected results, fixtures, dependencies and runner outside candidate control. Tag expectations by origin. An agent-written test is a hypothesis until independently supported.
2. Compare base and candidate in fresh isolated states. Verify failure identity, check inventory, filters, skips, mocks, dependency and configuration changes. A startup error turning green cannot demonstrate a fixed assertion. A legitimate test migration needs an explicit reviewed exception.
3. Compare typed outputs outside the guest where possible. Label weaker in-process evidence. Keep hidden checks and results out of the repair loop. A smaller early suite only changes order. The complete frozen set must cover the exact delivered revision. Preserve flakes and pre-existing failures under an explicit exception policy. Never rerun until green.
4. Report a false green whenever a positive claim contradicts independent grading, required evidence is stale or missing, or policy or external effects remain unresolved. Never claim a patch is bug-free.

## 4. Runtime and scheduling

Start small. One foreground Rust controller owns the event sequence and budget. A pure state machine proposes effects. A trusted executor boundary validates, reserves, dispatches and records them. Keep filesystem walks, process waits, codec work, guest setup and sync operations off the UI event loop. Use bounded channels, one logical writer per task and a small blocking pool. Adopt a shared broker only when simultaneous sessions justify it. No idle model, polling service, eager repository index or prewarmed guest by default.

|Component|Implementation contract|
|---|---|
|Controller|One reducer per task. Pass typed IDs between tasks. Keep durable bodies in the store. Termination, policy revocation and quota changes use a reserved control queue.|
|Broker|Separate credential and network rights. Reuse connections only within the same endpoint, identity, TLS, proxy, residency and retention profile. No general forwarding service.|
|Guest manager|Create from a trusted, immutable clean image. Add an immutable source base plus a task-private writable layer. Separate temporary output and dependency layers. Enforce process, CPU, RAM, disk, descriptor and wall limits.|
|Checker|Select frozen check definitions outside candidate control. Launch code inside isolation with private output. Evaluate externally whenever possible. Starting a fresh candidate check need not rebuild a clean image.|
|UI and extensions|Subscribe to bounded previews plus sequence watermarks. On lag, discard duplicate progress and resume from the durable sequence. Never drop a grant request, incident, failure or terminal state silently.|

### Trace the longest chain of dependent work

Give every model request, batch, command, read, snapshot, sync, render and user wait a span with task, span, parents[], revision, queue/start/first_byte/finish, cpu, bytes, outcome, cache, charge, memory_scope. Use monotonic durations on one host. Correlate guest and host using IDs, never subtract unsynchronized timestamps. Separate human idle time, model first-token delay, generation, command runtime and local scheduling. Record uncertainty for missing provider breakdowns.

Build the dependency graph from actual waits, including contention for a limited slot. Measure user-visible elapsed time directly. Use the longest dependency path to decide what to optimize. Overlapping two 10-second spans can cost 10 seconds. Summing them as 20 manufactures savings. For each proposed shortcut, compare a fresh run with the same work and quality. Trace replay is an estimate when scheduling would change.

**First instrumentation patch.** Store request and operation IDs with a monotonic sequence, plus parent links. Compute each decision gap from the last blocking input becoming ready to the next useful action. Classify the gap as waiting, model computation, controller work or unknown. Count repeated reads, unchanged test reruns, invalid edits and model calls whose only result was to relay a tool outcome. Detect a wasted turn with replay or independent review before automating it.

### Queue discipline

1. Reserve control, completion-check and cancellation resources before optional work. Serve interactive requests ahead of background jobs with a bounded share for older tasks. Use byte-weighted fairness across sessions and a separate cap on expensive model calls.
2. Permit at most one speculative local check initially. Give it a pinned input revision and private scratch. No extra model, external effect or host write. Admit only when the conservative chance of use times hidden wait exceeds launch, contention and cancellation cost in milliseconds, with spend and memory checked separately. Unknown benefit means off.
3. Start an approved baseline reproduction alongside independent source inspection. Release a result only if every dependency and grant remains valid. Cancel superseded work, account for resources, retain verified facts whose scope still matches.
4. A cancellation seals new dispatch immediately, revokes unconsumed grants, starts guest-wide termination and reconciles external effects. A process group alone cannot prove teardown. Keep control responsive when the output sink stalls.
5. Suspend idle sessions as small references to durable checkpoints. Recreate only the working set on demand. A warm pool is allowed only for measured repeat use, with a fixed memory limit, expiry and no prior credentials, mutable project state or surviving processes.

Do not transfer the bottleneck. If a test runs 30% faster but starves generation, increases foreground wait or makes an on-device model swap memory, reject the combination. Schedule local inference, TypeScript servers, compiler workers and guests against the same physical headroom.

## 5. Memory is a scheduling constraint

**Three different budgets.** Bound bytes owned by NymCode, measure actual resident memory, and separately limit the whole workload including tools, guest, build cache and local inference. A tiny controller that launches four 2 GiB compilers is an 8 GiB scheduling decision. Do not multiply shared pages by process count or add guest counters to host totals that already include them.

### Proposed starting limits

Use byte permits acquired before allocation. Every producer reserves space for its result or has a bounded spill path. Never wait for downstream capacity while retaining the only buffer the consumer needs. Share a fixed pool per foreground controller or broker. Cold pages and inactive sessions should cost nothing beyond their descriptors until used. The figures below are engineering limits for the normal profile, subject to validation.

|Owned state|Limit|Overflow behavior|
|---|---:|---|
|Shared controller pool|8 MiB|2 MiB I/O slabs, 2 MiB metadata pages, 2 MiB transport scratch, 1 MiB control reserve, 1 MiB spare. Do not lend the control reserve to data queues.|
|Active task|2 MiB|512 KiB request and response staging, 512 KiB change and check state, 512 KiB recent evidence, 256 KiB UI and events, 256 KiB spare. Page or queue overflow.|
|Concurrent tool stream|128 KiB|64 KiB read buffer, 4 KiB head, 32 KiB rolling tail, 16 KiB diagnostic window, 12 KiB carry and decoder state. Charge stdout and stderr separately.|
|Parked task|64 KiB|Keep only root IDs, watermarks and bounded summaries. Rehydrate bodies on demand. Close idle guest and session-specific network resources.|
|One attached UI|512 KiB|Store row references, draft and a visible window. Large paste becomes a scoped attachment. Expand paged content on demand.|

For four active tasks, eight open streams, six parked tasks and one UI, the owned-capacity envelope is 17.875 MiB. This counts pool capacity only. Account separately for executable pages, allocator slack, stacks, TLS internals, kernel buffers and third-party libraries. Samples must report these gaps. Standalone controllers each pay their own fixed cost. Measure ten independent terminals as well as a shared controller.

**Implementation.** Use compact integer IDs and byte ranges into immutable pages. Keep a bounded page cache for path and event indexes. Drop pages after the last reader. Copy a small surviving slice out of a large buffer when retaining it would pin the backing allocation. Never collect an entire session as strings or deserialize all historical events into a JSON tree. Reuse moderate buffers and release exceptional allocations at phase boundaries. Test the system allocator before changing it.

### Stream a tool result once

1. Drain both pipes independently even with a slow terminal or disconnected client. Split reads at arbitrary byte boundaries. Track original byte offsets, exit status, encoding errors and truncation separately. Handle a single 500 MiB line without allocating a line-sized string.
2. Send each chunk through bounded diagnostic extraction, permission checks and streaming secret handling. A cross-chunk marker must survive. An ambiguous sensitive span is withheld. Escape for the destination. Keep exact source for authorized edit operations separate from display text.
3. Retain a compact head, rolling tail and the most useful failure region. A known test failure includes the assertion, expected and actual, first relevant local frame, check ID and revision. Byte limits outrank line counts. The UI receives handles, never the complete log.
4. Persist permitted data asynchronously under a separate disk quota. If optional capture falls behind, discard excess while continuing to drain and report lost ranges. If the missing bytes are needed for acceptance, terminate or mark unavailable. Never certify a partial parse. Keep durable effect and control events on a separate path.
5. For provider streams bound compressed and decoded bytes, nesting, current field, event count, pending tool arguments and total outstanding bytes. Page large supported fields or stop explicitly. No execution from partially parsed arguments. Use a bounded media worker with pixel and decoded-byte limits. Preserve the original attachment or disclose omissions.

### Admit work before memory spikes

At dispatch require committed_capacity + new_peak_reservation + safety_margin ≤ configured_limit and sufficient host headroom. Count each allocation domain once. For running children reserve the greater of current use and their reserved peak. Use a conservative cold-start reservation until enough samples exist. Key distributions by toolchain, command family, project size and concurrency. A measured p95 improves scheduling but cannot replace a hard boundary.

Example with a 4 GiB allocation limit, 512 MiB margin and 768 MiB already committed, two additional 1.5 GiB test workers do not fit. Start one. Clamp nested parallelism to the same allocation. Under pressure, cancel speculative work, reclaim inactive pages, retire warm guests, then queue foreground jobs. Stop safely if a single required operation cannot fit. Never silently drop a check. On Apple Silicon include model weights and inference cache in the same unified-memory plan.

On Linux sample process proportional set size (PSS) for attribution and a dedicated workload cgroup’s current, peak, pressure and OOM events for enforcement and diagnosis. On macOS report host physical footprint, guest high-water mark and system pressure separately. Report unsupported counters explicitly. Record per-task incremental and machine-wide peaks. Linux cgroup v2 supplies aggregate limits. Treat VmHWM as an approximate process counter. Sample around fork, tool start, peak output and exit, including short-lived children.

## 6. Source, revisions and search

### Fast start without stale evidence

**Read-only.** Start with targeted file and symbol reads under a validated root. Record identity before and after reading. Label a changing view as live. A host-side reader only performs trusted, non-executing operations. No project config evaluation, repository-supplied executable, plugin or shell in this path. If an answer requires whole-tree consistency, freeze the view first.

**Execute.** Seal an immutable manifest of approved working bytes, explicitly included untracked files, modes, link identities, omissions and the relevant project configuration. Treat working, staged and committed data separately. Preserve the original index and refs. Reconcile reads taken before the seal. A filesystem clone is an optimization. Require a real snapshot or a stable source for point-in-time claims. No writable hard links back to the host. If capture is incomplete, explain which promises cannot be made.

**Increment.** Use sorted immutable directory records. Hash length-delimited entries with names, type, mode and content or child ID. Path-copy only modified directory pages and ancestors after typed edits. A rename touches both parents. Build all changed pages before switching the root pointer. For arbitrary shell mutations rely on a tested isolated writable-layer diff including deletions, opaque directories, links and metadata after quiescence, or rescan fully. Watch events only invalidate. Overflow, missing epochs, mounts and uncertain writer state force a rescan.

**Share safely.** A project may reuse read-only blobs inside one trust scope. Fork by root ID. Maintain per-revision changed-path records and deletion markers. Start with at most eight lookup layers, then flatten after checking the resulting manifest against the original. Garbage collection follows live roots, outstanding checks, recovery entries and in-flight readers. Bound retained revisions and bytes. A quota error blocks new changes before destroying required recovery state.

**Separate rebuildable output.** Only known runner-owned temporary outputs with an approved regeneration rule may live outside versioned source. Build into fresh private scratch. A path name such as dist alone proves nothing. Treat checked-in generated files, user fixtures and unknown output as source until classified. Rebuild before a required check when inputs or environment change. Measure rebuild time as part of rollback.

### Search without a mandatory index

Start with the project’s fastest safe exact search. Test one versus several threads and one combined pattern scan. Use a source pack only for an already sealed revision with repeated demand. An optional pack stores immutable byte blocks, a paged offset directory and a small changed-path overlay. Fold packing into necessary capture if it wins. Do not rewalk the project just to populate a speculative cache.

- Compare expected_remaining_scans × (tree_ms − pack_ms) with incremental construction, validation, invalidation and rebuild cost. Use conservative per-project measurements. A nonpositive saving disables the pack. Keep the memory and disk test independent. Do not multiply by raw pattern count when one scan serves several patterns.
- Resolve base hits to exact path, offset and line. Suppress every base hit for a replaced or deleted file. Search all changed and new files separately and merge deterministically. Match access rules, ignore policy, file boundaries, ordering and truncation. Unsupported multiline, binary, encoding, link or regex semantics fall back to the reference path.
- Use bounded positional reads or verified immutable mappings with explicit lifetimes. Never map mutable untrusted files into the controller. Prefer plain search while an index is missing, stale or suspect. Any mismatch with a clean search quarantines the optimization.

**Evidence reuse is stricter than search.** Default check key includes principal, complete revision, command and arguments, checker, runner image, environment, dependencies, policy and freshness. Reuse only approved deterministic results with all inputs controlled. Time-dependent, networked, random and flaky checks require fresh execution. A later build integration may narrow dependencies only with enforced declared inputs, including negative dependencies, and independent clean-run auditing. Until then affected-test selection only changes order.

## 7. Token, model and transport costs

Maintain three projections of the same events. The private journal supports recovery. The model sees the smallest useful current evidence. The user sees the patch, behavior and open risks. Each projection has its own retention and disclosure policy. Rebuilding one must never execute past tools.

### Keep what is cheap, remove what is dead

1. Freeze the stable model-specific prefix, instructions and wire schema within a context window. Split provider serialization into immutable message fragments plus a small current tail. Stream fragments through bounded write buffers. Cache encoded fragments only within the matching principal, model, codec and policy. Test against the canonical serializer for exact request equality. Streaming saves local copies. A stateless endpoint still receives the necessary history.
2. Use exact, fresh spans for edits. Keep prior results behind scoped handles. Mark superseded diagnostics and old images reclaimable without rewriting history on every turn. Preserve mandatory instructions, open conditions, user corrections, evidence identities, pending tool pairs, unresolved effects and cost state. A policy revocation takes effect immediately.
3. At a legal rebuild boundary estimate the extra cost of stale tokens per future call versus the cost of regenerating the retained prefix, a summary, retrieval and expected extra turns. For stable prices, 20,000 stale tokens at 0.1× read price cost 2,000 input-price units per call. A rebuild costing 12,000 extra units breaks even after six comparable future calls. Include the actual suffix invalidated, provider-specific write terms and cache misses.
4. Compare predicted savings against a simpler policy that defers cleanup until capacity is tight. Also trial accumulating the cost of stale reads until it covers a rebuild, resetting after a sweep. Past expense alone cannot justify rebuilding a task that is about to finish. On hard capacity pressure, reserve response and tool capacity, omit stale observations first and summarize prose last. Never split a required protocol pair. Stop if mandatory state cannot fit.
5. Track effective cached share, eligible hit rate, new input, generated output, reasoning where reported, payload bytes, per-request latency and bill separately. Never pad, send idle keep-alives for billing optimization or infer actual cache hits from local hashes. Distinguish changing the model from changing the harness in every trial.

### Route by demonstrated ability

|Observation|First response|Stop or escalation|
|---|---|---|
|Invalid tool request|Return the exact schema error and one valid shape. No dispatch.|One corrected attempt. Continued invalidity stops that operation.|
|Stale or ambiguous edit|Return fresh exact bytes around the conflicting range. Reject the write.|Offer an anchored or smaller edit using the existing schema. Never approximate a match.|
|Repeated search without a new location|Return one targeted symbol, caller or bounded map if available.|After one unsuccessful intervention, expose the missing information and pause that path.|
|Same failing behavior after an edit|Compare expected and actual on a smaller witness. Identify what the last edit did and did not change.|Change the hypothesis or stop. Repeating a known bad revision spends no additional model call.|
|External outage, blocked permission, unsupported tool|Return the true cause and preserve user input.|Wait, ask for the missing decision or stop. Never “fix” infrastructure by adding a prompt.|
|Already satisfied or no change requested|Verify the existing state or answer with references.|Allow a justified no-op. No generated diff needed.|

Progress means a new relevant fact, changed evidence, a distinct candidate, a resolved uncertainty or a user decision. A new command spelling does not count. Track recent failure fingerprints and revision identities with bounded history. Default to one targeted intervention per failure class and two consecutive no-progress decisions before pausing that path. Global time, spend and action limits still apply. Recalibrate these defaults on real traces.

Select optional help by observed failure type, context headroom and measured performance of the pinned model and tool format. An unknown combination starts minimal with all required instructions. A model switch creates a visible context boundary. A cheaper model that needs more attempts may cost more. No autonomous upgrade, account change, data transfer or trust expansion.

### Provider boundary

Pin endpoint, principal, model revision, codec, features, pricing date, error mapping, limits, region, retention and cache semantics per route. Distinguish mock support from live entitlement. Unknown restricted eligibility blocks the route. Start with an approved metered API. Keep consumer credentials out of CI and improvement runs. Never change billing, exposure or provider silently.

- Validate stream framing, order, IDs, bounded arguments and terminal state before dispatch. Distinguish overload, revoked access, quota, refusal, invalid input and ambiguous disconnect. A bare HTTP 400 never justifies automatic compaction. Retry only safe failures with bounded delay.
- Keep opaque continuation fields scoped to account, provider, model and endpoint. Never fabricate signatures. When continuity is unsupported use a visible fresh checkpoint or stop. Serialize refreshes across processes, atomically replace the whole token set, stop local use on logout and report unconfirmed revocation.
- Use documented SDKs. Negotiate each protocol version separately. Bind an MCP tool to verified origin, principal, name, schema, operation and arguments. Reauthorize material changes. Recheck all callbacks. Import only advisory results if an adapter can act outside policy. Skill exports cannot grant rights on another system.

## 8. Trust, publication and recovery

### Authority precedes speed

Enforce rights outside the model and executor. For arbitrary code the host must constrain every reachable effect at the isolation boundary. A shell command classifier is insufficient. A compromised host administrator or trusted controller is outside this claim.

|Boundary|Required design and rejection behavior|
|---|---|
|Authority|Managed restrictions and user grants bound the maximum. A repository may request less. Project files, tools, model text, caches and imported skills cannot add authority, change accounts, approve commands or redirect data. Hard deny always wins. An unanswered request in CI is blocked.|
|Approval|Bind a one-use grant to the authenticated session, task, action, argument digest, exact resource, destination, revision, policy version, expiry and budget. Revalidate at dispatch. Watch for changes after preview. Separate trusted input from rendered model text. Require a fresh action tied to this prompt, reject buffered/pasted input, and require deliberate confirmation for consequential writes. A delay is only a UI aid.|
|Execution|Use a tested ephemeral Linux guest for untrusted work. A pinned, restricted rootless container profile may be offered under an explicitly weaker threat model. No live host checkout, home, host sockets, shared writable packages, credentials, network, devices or control files. Isolate process tree and scratch. Constrain CPU, RAM, disk, process count, descriptors, time and output. Fail closed when a required capability is absent.|
|Files|Open through one validated project root. Resolve components safely at use, including on insensitive filesystems. Reject escaping links, device files, FIFOs, unexpected hard links, alias collisions and unsupported metadata. Inspect symlinks as data. No inferred permission for nested repositories. Apply these rules to import, patch, export, backup and restore.|
|Network|Tool networking off. Provide approved, digest-pinned offline dependencies or a separate fetch service with a narrow typed request. Construct URLs at the broker from an approved source and lock entry. Revalidate every destination and redirect, pin the validated connection target, verify TLS name, bound size and deny unexpected address ranges, headers, queries and credentials. No general host relay or trusted loopback.|
|Credentials|Hold credentials only in the trusted broker, using OS key storage or explicit session-only input. Scrub inherited environment and handles. Separate connection pools by principal and security profile. Authenticate both IPC endpoints and scope requests per session. Owner-only directories and local peer identity are necessary but insufficient on their own.|
|Logging and privacy|Restrict initial import and outbound content. Show the model destination and permitted scope. Never include credential files by default. Scan for accidental secrets before egress and persistence. Exclude or pause on sensitive material. Store no raw secrets, privileged deliberation or hidden test bodies in a shareable log. Redaction is fallible. Treat tool output as sensitive by default.|
|Extensions|Run hooks, LSPs, analyzers, build steps and adapters inside their allowed isolation. Validate every callback, handle and version. A post-hook can report or stop subsequent work. It cannot undo a completed action. Reject unapproved executable packs and mutable tool identities.|

**Data lifecycle.** Keep local metadata private. Proposed expiry is seven days for permitted observations and 30 days for receipts, with explicit pinning and separate disclosed recovery holds. No-history mode keeps the minimum necessary effect ledger and disables incompatible operations. On deletion purge derived indexes and unpinned copies. Disclose unavailable replay and external retention limits. Encode terminal controls, invisible characters and ambiguous path display separately for each destination. Never log credentials, raw prompts or authorization URLs by default.

Sending data to a model is a network action. An offline guest can print private data. Check every outgoing turn, expansion, export, retry and model switch. Withhold detected secrets. Treat permitted outputs as sensitive. Pattern scanning alone cannot enforce confidentiality.

### Publish only the candidate the user saw

1. Review. Show the diff against the working view. Identify behavior, tests, dependencies, generated files, permissions and control surfaces. Require review before control changes can activate. Candidate configuration cannot select the checker.
2. Publish. Export an inert patch and base manifest outside the source tree. Later host apply requires genuine exclusive control and a fresh comparison of all preimages, modes, paths and creation absences. On conflict or missing exclusivity, offer export only. Journal intent and backup, install per file and verify postimages. Multiple files are not atomic together. On interruption compare each path with both known states. Stop at a third value.
3. Undo. Rewind selects a private revision. Host undo proposes a guarded inverse patch. Never reset real refs, index or unrelated files. Each session owns its writes. Recheck after merging. Expose dependency regeneration. Require explicit user authority bound to exact content and destination for commit, signing, push or PR. No force push.

### Durability without a sync per token

Use a single writer per task journal with versioned, bounded, length-framed records, sequence numbers, integrity checks and a rebuildable index. Put larger permitted payloads in a scoped content store. Persist bytes, sync, atomically install, sync the containing directory as required by the storage backend, then commit references. Detect short writes and unsupported durability semantics. A local digest can detect ordinary corruption. It cannot establish independent authorship.

Coalesce disposable progress and token deltas. Group compatible durable intents in one flush only when no member dispatches before the shared durability barrier. Never batch an authorization decision across policy versions. Persist revision roots and effects independently of transient UI state. A paid or external dispatch has a durable record before transmission. The final receipt must be durable before announcing completion.

|Action class|Required invariant on restart|
|---|---|
|Pure read of a fixed snapshot|Reuse a complete result or run again under current rights. A live read is a new observation.|
|Private mutation|Commit one visible revision pointer after sealing the output. Drop incomplete unreferenced work. Never replay an arbitrary shell command in a changed environment.|
|Metered inference|Reserve before sending. Track request, observed usage and unconfirmed charge separately. A lost response can still cost money. Do not silently retry across an uncertain spend cap.|
|Service with documented deduplication|Persist intent, request digest, service scope, key and expiry before dispatch. Retry only the same request within that contract. A changed payload requires a new decision.|
|Other external write|Persist intent first. On lost acknowledgement, reconcile against the destination. Confirmed completed, proven absent and unknown are distinct. Unknown blocks retry and final verification.|

Encode effect IDs from unique logical operations. Repeated user text is allowed. A known retry retains its ID. Serialize claims on pending work. Reauthorize pending actions after reconnect. Once an intent exists, losing the acknowledgement is enough to require reconciliation. A cancelled request can still have remote effects.

**Recovery path.** Validate the latest full checkpoint and replay complete events in order. A checkpoint includes revision roots, active branch, instructions, outstanding grants and revocations, unresolved actions, pending tool pairs, budget ledger and provider continuations. Invalidate one-use grants across restart. Any bounded-tail optimization requires a valid checkpoint. If it is missing, replay fully or offer read-only inspection. Quarantine internal corruption. A torn final record can be ignored only when earlier state safely accounts for pending work. Garbage collection respects active, forked, retained and recovering roots. An out-of-space reserve is best effort. If durable intent cannot be stored, do not dispatch.

**Budget path.** Atomically reserve a conservative upper estimate of input, output, reasoning and tool fees across parent and children. Enforce request, wall-time, step and concurrency limits. Reserve completion checks first. Reconcile once against usage. Preserve an outstanding reservation on ambiguous failure. If a reliable upper bound is unavailable, block strict-dollar requests for that route or use a provider-enforced ceiling. Use a monotonic clock for elapsed time, a suspend-aware one for deadlines, and wall time for reporting. Revalidate after sleep. Never claim hard control over a third party’s final invoice.

**Receipt schema.** bolt.receipt/1 records task, frozen contract, base and candidate IDs, environment, policy, observed check origins, before and after outcomes, omissions, status, host changes, unresolved effects, elapsed spans and usage provenance. Private evidence contains immutable references, alternative candidates, reservations and expiry. Public output must stand on its own after sensitive references are removed. A missing required assertion, lost stream, stale receipt or unsupported runner cannot produce a verified label.

## 9. Learn what to stop doing

Within a task, adapt to observed errors. Within a project, reuse approved routines under exact guards. Across projects, propose versioned changes for human review. Never write global preferences autonomously.

1. With consent, count redundant actions, user corrections, abandoned runs and successes. Store sanitized categories by default. Require opt-in for trace content.
2. Predict one avoided step. Test a deterministic change on stored inputs. Require fresh trials for behavior that would change a model decision.
3. Split by repository family, issue lineage and time. Separate development, selection and sealed grading. Remove exposed cases from future evaluation. The optimizer cannot alter criteria, permissions, budgets, labels, retention or promotion gates.
4. Promote a versioned, scoped proposal only after review. Teams may preauthorize selection among already reviewed alternatives. On incompatible model or environment, failed guard, false green or safety incident, disable the optimization, invalidate derivatives and retain the reason. Challenge optional rules against their removal.

### Turn an expensive failure into a cheaper operation

Observe repeated work as structured events. For example, several TS repairs search for the same package-specific test selector. Propose a finite mapping from package identity and pinned runner version to a registered check. Validate it with missing packages, changed manifests, renamed tests and wrong runner versions. If successful, the next matching run needs no prompt addition, model learning or source-code generation to choose that check.

Each proposal contains its scope, triggering observation, deterministic preconditions, expected saved operation, quality risk, counterexample, experiment ID, lifetime, owner, fallback and removal condition. Keep permission to run separate from eligibility to suggest. Default to one active optional intervention per failure class. No self-issued authority.

**Economic gate.** Include discovery, evaluation, review, storage, misses, invalidation and maintenance. A $6 discovery saving $0.04 net per use needs 150 uses to break even. Compare against doing nothing, a static project command and spending the same budget on one more attempt. If an explicit recipe is equally good, keep that. Reject optional learned help when evidence is inconclusive.

**Learn from rejection.** Try a nearby invariant, a boundary value, repeated application or a trusted slow implementation to distinguish a plausible wrong patch. Minimize the input while keeping the disagreement. Freeze reviewed examples as development regressions. Include fresh checks selected independently. The earlier finite graph experiment found two examples covering all five known errors, yet the selector detected only two of six withheld variants. Scheduling known cases first is useful. Granting them final authority would hide new mistakes.

## 10. Evidence for this revision

### Local experiments · 20 December 2026

The accompanying performance lab contains scripts, raw samples, environment notes and limitations. Linux x86-64, ripgrep 15.2.0, Python 3.12.16 and GCC 14.2.0. All numbers below concern isolated experiments. No production NymCode binary, live inference, billing experiment or Apple Silicon measurement was available.

|Test|Observed result|Decision|
|---|---|---|
|100,000 generated small files, 50.18 MB, sparse literal|Warm medians of 362.26 ms for the faster directory configuration and 15.86 ms for a packed copy. 22.84× on this operation. Pack build took 5,724 ms.|Break-even at about 17 repeated scans under these assumptions. Avoid packing for one-off questions.|
|SymPy 1.14.0, 1,532 installed Python files|Four literals together took 18.53 ms on the directory and 19.38 ms on the pack. Packing lost before charging 137 ms of setup.|Ordinary batched search is the control. Do not select a method by repository size alone.|
|SciPy 1.17.0, 973 installed Python files|Across four query shapes the pack was 1.50–2.74× faster when warm. Measured setup was 142 ms.|Evaluate the specific query mix and reuse horizon. A side index needs a credible payback.|
|512 MiB generated stream, same small preview|Median Linux consumer peak resident estimate was 525,004 KiB retaining all bytes and 764 KiB with a ring. Median time was 3.173 s and 3.158 s respectively.|Bound memory. Do not infer a meaningful speedup. This omits durable capture, terminal rendering, redaction, guest and producer memory.|
|Simulated SymPy import migration, in memory|615 sites across 547 files. Literal replacement also matched seven unintended sites. The typed request was 217 bytes versus a 257,926-byte unified diff. The Python expansion and checks took 17.92 s in one run.|Use a reviewed structural operation where cheaper. Include local work, discovery and review. The request used known counts. No runtime validity or token saving is established.|
|Two sanitized [TraceLab examples](https://github.com/uw-syfi/TraceLab/tree/main/example_sessions/sanitized), five user turns, 19 model rounds|79.936 s of combined tool intervals within 218.122 s of observed windows. Even eliminating every such interval would yield about 1.58× with all other time fixed.|Optimize the number of decisions and work between calls. Two examples cannot predict another workload.|

Search trials used one warm-up per arm, nine measured samples per synthetic condition and 31 per installed-source condition. Both used the faster median of one- and four-thread directory search against one pack thread. Exact paths, line numbers and text matched a separate scan on the tested queries. No production security or durability requirements were exercised by this search test. File layout and implementation language affect setup. Treat microbenchmarks as engineering clues.

### What the research supports

- TraceLab and Agentic Coding in the Wild describe large differences between tool workloads and cache reuse within a turn, across turns and after model switches. Profile actual sessions. Neither establishes one best model policy.
- AgentCgroup found tool-driven memory spikes and substantial OS time in its sandboxed sample. This is a reason to budget descendants and measure a second workload, even when tool time looks small in the examples above.
- DeltaBox and PruneFS support testing change-only checkpoints and separating regenerable outputs. Their operating-system mechanisms and reported timings do not transfer automatically to a portable Rust CLI.
- Mark Now, Sweep Later motivates separating stale content from the timing of a rebuild. Token Reduction Is Not Cost Reduction demonstrates why to compare billed outcomes.
- Done, But Still Working reports 23% savings for one stopping rule while its quality-preservation test remained inconclusive. Cost-inefficient behaviors shows retrieval enhancements can increase cost. Benchmark the simpler option first.
- HarnessTax makes Pi a useful minimum-cost competitor. Harness-Delta Attribution supports testing transfer and equal-budget controls. These studies concern particular versions and tasks. Several are recent preprints.

## 11. Release criteria and build order

### Performance contract

Starting targets for pinned release builds on a named Linux machine and Apple Silicon machine. Run at least 100 trials per latency condition. Report p50, p95, cold and warm state, hardware, workload, software versions, ambient pressure, actual sample size and raw results. Separate startup to UI, first useful evidence and first safe action. Include setup in product comparisons.

|Surface|Proposed target|Disqualifier|
|---|---|---|
|Input and output|p95 key-to-echo under 50 ms during a 500 MiB flood. First received model chunk to render under 30 ms. Warm shell ready under 100 ms.|Delayed cancellation, a stalled pipe or lost required evidence.|
|Resume|p95 warm first page of 10,000 sessions under 50 ms. For 5,000 turns, p95 restore of verified control state under 150 ms with a valid checkpoint.|Missing effects, approvals revived, old evidence reported current. Time full recovery separately.|
|Resident memory|Investigate above 32 MiB PSS for one warm controller with one active task and UI on Linux. Target under 64 MiB for a shared controller with four active, six parked, eight streams and one UI. Report physical footprint separately on macOS.|Exclusion of extra helper processes from the reported architecture, unbounded queues or growth tied to transcript size.|
|Retention|After warm-up and quiescence, under 2 MiB retained growth per controller over 100 additional identical large reads. Run ten-session churn and a 48-hour soak.|Monotonic live-object or descriptor growth. Record whole-workload peak, pressure, swaps and killed jobs too.|
|Recovery and privacy|No known false verification, unauthorized effect, lost user work, silent charge, leaked restricted content or stale publication in mandatory tests.|One failure blocks release and disables the responsible optimization. Zero observations alone cannot establish zero risk.|

### A fair trial

1. Use 24 consented development tasks from at least six unrelated projects, balanced between TS/JS and Python. Include eight bugs, four features, four refactors, four investigations and four weak-check or incomplete-environment tasks. Include dirty, large and long-running cases. Separate read-only answers from changes.
2. Pin model, effort, provider, account class, prices, rights, deadlines, runner and equivalent external grading. Randomize paired order. Isolate caches and compare cold, warm and no-reuse runs. Compare Pi, a compatible model-native agent, the minimal NymCode loop and NymCode with one change. Where settings differ report a separate whole-product comparison.
3. Count a qualified success only for a correct delivered result within both time and spend limits, with current evidence and no unresolved effect or incident. Divide all billed dollars and total tokens separately by qualified successes. Zero successes gives an undefined ratio. Charge the full deadline to failed attempts for time-loss metrics. Track p95, review minutes, wrong acceptances, rework and 14-day regressions. Include all attempts. Use blinded product labels in human review.
4. Choose one primary benefit before evaluation. Estimate needed sample size using pilot variability, repository clustering and 80% power at one-sided 5% error. Use fresh repository families, clustered paired intervals and multiplicity correction for several decisions. Repetitions stay with their task. Missing charges, unreliable intervals or too few families mean experimental.
5. To promote an efficiency default require the upper confidence bound on the chosen cost, time-loss, token, review or peak-memory ratio below 0.85 and the lower bound on qualified-rate change above −2 percentage points. For a quality default require the latter above +3 points. Protect remaining cost, latency including p95, review, memory and token measures against over 5% deterioration. Set absolute limits for near-zero denominators. Apply safety gates independently.
6. To claim 10×, require an upper bound of 0.10 on the stated end-to-end ratio at protected quality. Include misses, fallback, setup, learning and review. State eligible share. A shortcut costing 4% of normal with free routing needs at least 93.75% applicability for a 10× overall gain at unchanged quality.

### Implementation sequence

|Gate|Deliver|What must be true next|
|---|---|---|
|A · Observe|One real reported failure, isolated baseline, patch, protected check, receipt, spans and cost ledger. Run the same checker on an existing agent’s diff.|Correctly reject a plausible wrong patch, changed test, missing result and old revision. Identify the largest observed delay.|
|B · Bound|Streamed controller, source isolation, cancellation, recovery, private export and budgets. One fake and one real model path.|Pass failure injection at durability boundaries, lost acknowledgement, revocation, interrupted stream, stale source, failed check, disk full, crash and pressure. Exercise real native profiles.|
|C · Remove|Two weeks of instrumented use and the development pilot. Test one change at a time, starting with the measured bottleneck.|Compare against ordinary batched search, project tools, equal-budget retries, minimal context and the strongest existing agent. Delete losing paths.|
|D · Transfer|Scoped learning, optional search pack or transformations, more providers, controlled host apply.|Fresh-task evidence, payback, rollback, independent reproduction and real compatibility fixtures for each new route.|

**First engineering ticket.** Generate the stale-link case, its wrong “clear all” fix and the correct private patch. Run through the same trusted checker and receipt renderer from a scripted action, a minimal agent and an external diff. Record setup, tool intervals, model decisions, time to first valid candidate, peak memory and review outcome. The first optimization is whichever measured removal shortens a correct delivery most.

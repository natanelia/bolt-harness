# Checking the controller with TLA+

The [private sibling model](sibling/README.md) checks how a new turn selects files from an earlier draft for relative imports or stable private names. Both engines explored 646 distinct states and detected 14 deliberately changed behaviors.

NymCode's TLA+ models describe decisions the harness makes even when a model returns invalid or misleading output. Run the same specifications with the locked `tla-ts` package and, optionally, the Java TLC checker.

## Switching an Amazon Bedrock connection

[Bedrock sign-in](bedrock-login/README.md) checks account selection, cancellation and permission before the first request and a follow-up. Both engines explored 292 distinct states and detected all 13 deliberate errors.

## Sandboxed access across folders

[The session navigation model](session-open/README.md) checks selection during a reorder, loss of the confirmation message and changes to project identity or policy. It covers both the earlier and corrected order of these operations.

[The nested layout model](common-layout/README.md) checks how a script imports from another branch without opening unselected files. A working directory can select among the opened copies. It cannot enlarge the tree or restore an expired grant. TLC and tla-ts agreed on 882 reachable states and detected all 36 deliberate errors.

[SandboxedChat](SandboxedChat.md) checks all four permissions. Sandboxed
can read eligible paths across folders, edit private copies and run a
supported script in an offline guest. A successful run stays unverified.
Every operation rechecks the session grant. Switching permissions in this
chat keeps the cache identity while dropping cross-folder history. The
[paired evidence](SandboxedChat.report.json) includes a same-letter renewal
at each of ten boundaries. [Replay any control](SandboxedChat.md#reproduce)
with either a mutation or witness name.

[Continuing a private draft](SandboxDraft.md) checks what survives the next
request. The chat keeps a task ID and digest. Only files inspected again
can enter the next guest. Failed attempts preserve the previous proposal,
and `/base` returns to disk without erasing the receipts.

[Selecting exact lines](selected/README.md) checks a group of `@` references
on top of an active draft, a permission change and a concurrent file save.
The model distinguishes capturing the copy, saving intent and sending it.

## Chat permissions in revision 3

[ChatPermissions](ChatPermissions.tla) covers the original Read only, Trusted and Full access choices. [The current PRD](../docs/PRD.md#3-one-conversation-and-four-permissions) also includes Sandboxed. A fresh selection creates a new grant generation even when the user picks the same permission again. Full access also requires a matching in-memory grant in this terminal. A peer's selection or a restart cannot supply that grant.

| Decision | What the model checks | Related implementation |
| --- | --- | --- |
| Change permissions | Preserve the project, account, instruction prefix, tool schema and usage. Send no warm-up request. Keep permission details in the changing observation. | [Chat](../src/chat/start.rs), [usage](../src/chat/statusline/usage.rs), [provider](../src/provider.rs) |
| Accept a proposal | Recheck the grant generation, binding and budget. Keep read-only requests narrow. A suggestion may influence the proposal, but a hook cannot grant access, dispatch a tool or spend an extra call. | [Grant](../src/store/trust.rs), [agent](../src/agent.rs) |
| Run a host command | Record intent and expire earlier live spans before launch. Reject a stale grant before spawn. On an observed interruption preserve the unresolved effect. A successful command or model claim cannot verify an edit. | [Host operations](../src/host.rs), [agent](../src/agent.rs) |

The [paired report](ChatPermissions.report.json) records 3,768 generated states, 1,138 distinct states and a maximum search depth of 10 for each engine. Both checked all 21 invariants and termination under weak fairness. Each rejected 44 deliberate changes and found 24 reachable examples. The [driver](check_permissions.py) checks the expected rule and shortest trace length, counting the initial state. The results are separate from the historical release totals below.

From the repository root, audit the saved evidence without running either engine. The audit compares source hashes, pinned versions, graph sizes and every expected result.

```sh
python3 -ISB formal/check_permissions.py --audit
python3 -ISB formal/test_permissions.py
```

For a fresh exploration, install the [locked engines](#run-locally), set `TLC` to the pinned JAR path and choose a new output file.

```sh
python3 -ISB formal/check_permissions.py --tlc-jar "$TLC" --jobs 2 --out /tmp/new-permissions.json
python3 -ISB formal/check_permissions.py --audit /tmp/new-permissions.json
```

The model starts with a representative usage history and takes one permission decision, at most one model request and one proposed operation. A peer can intervene once before the request, after the reply, before launch or during a command. The model treats binding checks, durable saves and independent grades as observations. A failed save represents failure before replacement. It assumes an atomic decision at each check and makes no claim about unobserved changes between checks, operating-system containment or real cache hits. It covers ordinary project chat without explicitly selected extensions.

Run the [Unix terminal test](check_permissions_runtime.py) separately with a built binary and Python 3.11 or newer. It opens local pseudoterminals and a Unix socket, then uses a scripted local provider. Its host commands run a Python interpreter in a disposable sibling folder. No external model or account is used.

```sh
python3 -ISB formal/check_permissions_runtime.py /absolute/path/to/nymcode
```

The runtime test joins the three original permissions with [Sandboxed](SandboxedChat.tla) and visits all 16 ordered pairs, including reselecting each permission. It checks the displayed usage, serialized local requests with only the current observation removed, permitted project reads and sibling writes, and stale citations. With two terminals it replaces a grant during a pending reply and during a running child. For each replacement permission, the test checks lock release, the terminal warning about possible host changes, the task ID and a refusal to retry. Replay must report one unresolved command, its interruption diagnostic and exit 6. The terminal with a revoked grant must withhold the previous answer. The fixture fixes the help level, supplies synthetic usage and leaves cached tokens unknown. These observations cover the fixture process and local transport only.

## Project chat with selected add-ons

[ProjectAddons](ProjectAddons.tla) takes one turn of [ChatPermissions](ChatPermissions.tla) with explicitly selected local advice or read-only tools. It starts with an existing read-only project grant for an ordered bundle of two skill documents, a local extension and Code Mode. The mapping below refers to [the project skill workflow](../docs/SKILLS.md) at `571d965` for Local and ChatGPT. A denied project route can still require independent per-request review. [AddonAuthority](AddonAuthority.tla) covers separate MCP approvals.

| Boundary | Checked rules | Runtime counterparts and assertions |
| --- | --- | --- |
| Managed rights | `InputRights`, `ReceiptRights` | [Options::permitted and Plan::permitted](../src/addons.rs) compare the selected capabilities against [managed policy](../src/policy.rs). The model checks all 64 pairs of requested and permitted subsets of Skills, Extensions and Code Mode. An unrelated grant cannot substitute for a missing right. An unused right need not be granted. |
| Selection and trust | `Explicit`, `Selection`, `Human`, `ExactBinding`, `Renewed` | [Options::read and update](../src/addons.rs) check Skills, Extensions and CodeMode rights and the pinned inputs. [Access::inspect](../src/store/trust.rs) binds the plan to the project, account and policy. [Session::selection_changed](../src/chat.rs) clears chat memory. The terminal fixture checks that new tools require review, exact re-selection can reuse the saved grant and altered bytes require review again. |
| Dispatch and disclosure | `FreshRequest`, `Dispatch`, `Paused`, `PlanBound`, `Inline`, `Mention`, `Catalog` | [Session::start](../src/chat/start.rs) keeps the selected plan but omits project add-ons from a Full access request. [Loaded::project](../src/addons.rs) includes compact advice. Above 2,048 aggregate bytes, an exact `$name` can include the requested body. The terminal fixture also checks that unrequested bodies stay out of the prompt and that tools return after leaving Full access. |
| Lookup and local operations | `FreshOperation`, `SlotScope`, `Order`, `LocalOnly`, `Authority`, `Advisory` | [Loaded::discover_skill](../src/addons.rs) resolves only current numbered slots. [Agent checks](../src/agent.rs) revalidate grants and inputs before using the result. The Rust tests `compact_advice_stays_inline_and_adds_no_operation` and `large_skill_slots_are_exact_advisory_and_separate_from_tools` check the size boundary, malformed slots and advisory payloads. The terminal fixture changes a skill while the model is replying. |
| Delivery | `Independent`, `Install` | [Access::check_task, current and publish](../src/store/trust.rs) compare the expected receipt and reopen selected inputs. The model checks that a late replacement holds publication even with a passing check. An eligible unchecked publication cannot acquire a verified label. |

The modeled plan alternatives are the initial bundle, the same bundle selected again after reopening chat, the two slots reversed, revised content, one compact skill and no selection. Clearing advice and changing its content clear the modeled local history. Reusing an identical saved binding does not restore the previous conversation. The prefix flag records local continuity only. Tool schemas and transmitted bytes may change when the selected tools change or pause.

The model explores one permission decision, one request, one proposed operation and at most one external change before dispatch, use or publication. It assumes atomic checks and previously validated paths, file reads, grants, policy decisions and independent grades. An enabled extension or Code Mode call represents a validated read over the sealed view. An explicitly authorized host action represents a separate live operation. An unchecked publication assumes all its other required conditions. The model omits the program interpreter, path resolution, process teardown, filesystem races between observations, provider caching and exact wire serialization. Runtime mappings identify concrete tests where available. They are not a proof that Rust implements the specification.

Each engine explored **7,029 generated states, 1,934 distinct states and depth 7**. Both checked 22 invariants and termination under weak fairness, rejected 63 deliberate mutations and reached 26 positive and negative examples. The [independent driver](check_project_addons.py) checks the exact violated rule and shortest trace length including the initial state. Its [paired evidence](ProjectAddons.report.json) binds the model, configuration, driver, shared runner, audit helper and package lock. Prior permission and release reports are unchanged.

Audit the saved report and its corruption controls from the repository root.

```sh
python3 -ISB formal/check_project_addons.py --audit
python3 -ISB formal/test_project_addons.py
```

For fresh runs use the [locked engines](#run-locally) and set `TLC` to the pinned JAR. The separate [terminal fixture](../scripts/check_project_skills.py) needs a built Linux binary, local Unix sockets and a pseudoterminal. Its assertions are outside the state counts.

```sh
python3 -ISB formal/check_project_addons.py --tlc-jar "$TLC" --jobs 2 --out /tmp/new-project-addons.json
python3 -ISB formal/check_project_addons.py --audit /tmp/new-project-addons.json
python3 -EsB scripts/check_project_skills.py /absolute/path/to/nymcode
```

## Finishing an exact edit in one decision

[GuidedFinish](GuidedFinish.md) follows one guided change plus a closing
summary from the current prompt through private sealing and the Trusted save
barriers. A combined finish can save a file while the result remains
unverified. The [runtime test](check_guided_finish_runtime.py) tries a
misleading summary, a cue from an earlier decision, concurrent revocation
and renewal, and exact UTF-8 boundaries. The [reproduction guide](GuidedFinish.md#reproduce)
includes the offline audit and both model checkers.

## Saving and reviewing a Trusted edit

[TrustedSave](TrustedSave.tla) follows a project save after the private journal commits. File A can succeed before file B is denied or interrupted. The saved prefix stays visible in the model, the effect remains unresolved and the original files remain on hold. The journal added `Installing` and `Installed` records in `b71a7d4` and save timing in `5b154d0`. The model explores 102 journal suffixes and 91 backup and timing combinations. It retains all 420 older cases for task files with separate `.install` and `.installed` markers.

| Boundary | Checked rules | Runtime counterparts |
| --- | --- | --- |
| Before the first exchange | `Admitted`, `Exclusive`, `PriorIntent`, `NoEarlyWrite` | [The agent](../src/agent.rs) keeps the journal lock returned by [Journal::commit](../src/store.rs) through publication. [Access::publish](../src/store/trust.rs) reserves space for both records, checks every target and persists original bytes before the intent. A failed intent sync or invalid originals block the first exchange. |
| File A and file B | `NoStaleSwap`, `Prefix`, `Bounded`, `FinalIdentity` | [The installer and Scope::observe_postimage](../src/source.rs) check each preimage and repeat the grant and policy check before exchange. Completion requires both staged identities, the expected revision and the unchanged neighbor. Re-selecting Trusted creates a different grant. |
| Journal replay | `Structure`, `Quarantined`, `Torn`, `Unsettled` | [replay_frames](../src/store.rs) checks the order, revision and integrity of records. An incomplete first record leaves no usable receipt. A torn settlement leaves an intact intent on hold. A completed settlement can survive a lost acknowledgement. |
| Original files | `OriginalsRequired`, `Withdrawal` | [Store::validate_originals](../src/store/trust.rs) checks the ordered path list digest, selected editable paths and numbered preimages against their sealed manifests. A failed final sync or recheck withdraws the settlement and preserves the intent. |
| Earlier saves | `Private`, `BoundMarker`, `Recognized`, `Orphan` | [Store::observe_install](../src/store.rs) checks both legacy marker names. A project patch with neither marker and a surviving backup directory has an [outstanding effect](../src/store/launcher.rs). A legacy marker alongside a new save also blocks reuse. |
| Late stop | `Stopped`, `Physical`, `ReviewOnly` | [SaveTiming](../src/runtime.rs) samples the clock after checking the postimage and before the final sync. [Receipt::saved](../src/store/trust.rs) records a completed project change even when the observed cancellation or deadline takes precedence. Review can proceed. Export remains blocked. |
| Explicit forget | `Held`, `BackupHold`, `Keep` | [Store::plan_removal](../src/store/retention.rs) withholds confirmation during recovery. A backup directory or marker also prevents ordinary removal after a successful save. This hold permits review of an otherwise current task. |
| Reuse | `Clear`, `ApplyOnce`, `Explicit` | [Receipt::basis](../src/store.rs) rejects unresolved work. [Apply::run](../src/store/impact.rs) refuses another publication preview for a saved patch. [Transfer](../src/store/publication.rs) permits a partial forward export only with explicit `--unverified`. |
| Live evidence | `Location`, `Reconstructed`, `Pinned` | [Receipt::checked_postimage](../src/store.rs) reopens the candidate, checks saved identities, recovers the base with the inverse and validates the original evidence. [Impact](../src/store/impact.rs) uses the current base for private work. An externally installed undo requires the current candidate. |
| Final result | `Reopened`, `NoPhantom`, `NoUpgrade`, `Output` | [Store::note](../src/store/review.rs) and [Material::process](../src/store/publication.rs) recheck the receipt and source. An interruption can leave a draft or a complete but unacknowledged result. A note leaves the checker grade intact. Package verification reports integrity and runs no tests. |

The model assumes a cooperating journal reader, an independently graded private task and atomic observations at the modeled checks. The [chat permissions](ChatPermissions.tla) and [add-on](ProjectAddons.tla) models supply the grant and selection assumptions. A save without a frozen check represents the narrow, explicitly finished partial case. Revocation observed before the next swap blocks that swap. It cannot reverse the first file or prevent an unobserved change after the last check.

After classification the next operation receives the receipt class, host binding and evidence format. This merges equal histories. An unresolved host effect blocks reuse regardless of the recorded grade. A current journal and a version 2 marker both bind the changed file identity. A revision-only marker lets the first live read accept an equal-content replacement of an editable changed file. The final recheck still requires that observed identity. The original marker-only model is available at commit `3fa7df1`.

The unavailable state combines a torn first frame and rejected journal corruption. It means the operation gets no usable receipt or removal confirmation. It makes no claim about moving files to a quarantine directory. The model assumes a successful withdrawal after one failed settlement, detectable corruption and at least one surviving recovery artifact. Loss of the entire save suffix and every backup can resemble private-only work. The model does not cover hostile state rewrites, filesystem guarantees, patch parser correctness, backup disposal or general rollback. [Inverse](Inverse.tla), [ReviewNote](ReviewNote.tla) and [Retention](Retention.tla) cover the separate package layout, note withdrawal and removal steps.

The [paired report](TrustedSave.report.json) records 8,352 generated states, 2,529 distinct states and maximum depth 7 per engine. TLC and tla-ts each check 34 invariants and termination under weak fairness. The [driver](check_trusted_save.py) requires each of 99 mutations to violate its designated invariant and each of 60 reachable examples to have the expected shortest trace length, including the initial state. Every invariant has a negative control. These results are separate from the historical release totals.

Audit the report from the repository root. For a fresh run, use the [locked engines](#run-locally), set `TLC` to the pinned JAR and choose a new output file.

```sh
python3 -ISB formal/check_trusted_save.py --audit
python3 -ISB formal/test_trusted_save.py
python3 -ISB formal/check_trusted_save.py --tlc-jar "$TLC" --jobs 2 --out /tmp/new-trusted-save.json
python3 -ISB formal/check_trusted_save.py --audit /tmp/new-trusted-save.json
```

The separate [Linux terminal fixture](../scripts/check_saved.py) exercises actual saves, stale review, changed identities, journal cuts, damaged originals, recovery holds and package comparisons with a local scripted provider. Its coverage is independent of the state counts above.

## Bedrock reservations and cache reporting

[BedrockBudget](BedrockBudget.tla) checks one request against an [operator-supplied planning budget](../docs/BEDROCK_BUDGET.md). It covers the accounting change in `58f57e2` and the historical receipt path in `1a193f3`. The request can use implicit caching even when the developer has not asked NymCode to place a checkpoint.

| Boundary | Checked rules | Runtime counterparts |
| --- | --- | --- |
| Prices | `ExactPeak`, `Ceiling`, `RoundOnce`, `Boundary` | [Rates::ceiling, price and fits](../src/store/meter.rs) reserve all allowed input at the highest applicable input price, then add output and a fixed allowance. The settlement rounds up once for the request. |
| Operator choice | `Admitted`, `Checkpoint` | [The agent](../src/agent.rs) requires metered consent and checks the sheet. [Plan::validate and template](../src/provider/bedrock.rs) permit a checkpoint only on explicit request with version 2 prices. |
| Dispatch | `Reserved`, `IntentFirst`, `Authorized` | [Meter::reserve and guard](../src/store/meter.rs) and [Agent::intent](../src/agent.rs) put the reservation before the task intent. A late denial can leave an attempt with no transmission. |
| Native usage | `Report`, `Normalized`, `Terms`, `ThisRequest` | [Converse decoding](../src/provider/bedrock.rs) sums ordinary input, reads and writes. Output plus inclusive input must equal the provider total. [Agent::settle](../src/agent.rs) prices this effect's report. A malformed tool can still carry chargeable usage. |
| Interruption | `Held`, `SettledOnce`, `Within`, `Pending`, `Release`, `NoRetry`, `NoReuse` | [Meter::settle and Balance::restore](../src/store/meter.rs) and [the task journal](../src/store.rs) have separate acknowledgements. A lost reply keeps the reservation open. A completed settlement can coexist with a pending task. A separate future authorization cannot replay the original effect. |
| Historical and current evidence | `Compatible`, `Historical` | [Receipt::valid_estimates](../src/store.rs) checks the ordered lines. Only an earlier version 1 receipt with no per-attempt details and no claimed cache reuse can take the aggregate-only branch. It remains historical. |
| Reported details | `Coverage`, `ReadDetail`, `WriteDetail`, `Ordinary` | [Usage::project_tokens](../src/store/tokens.rs) qualifies each breakdown independently across reported turns. Writes count toward new input. A missing count differs from a measured zero. |
| Ratios and uncertainty | `Incidence`, `Share`, `Effective`, `Unknowns` | [Token coverage](../docs/CONTRACTS.md#read-the-token-ledger) separates observed hit rate, token-weighted reuse on covered turns and effective share across all attempts. Eligibility and the actual invoice stay unknown. |

The arithmetic cut enumerates 192 legal splits across four synthetic sheets. It uses a three-token input limit, two-token output limit, one unit of fixed allowance and prices in quarter-units. Ordinary input costs four quarters and output costs three. The three version 2 sheets make ordinary input, cache reads or cache writes the most expensive input class in turn. The independent bound checks both exact fit and one unit short. Production uses the configured input maximum, 4,096 output tokens and prices per million.

The live cut distinguishes absent, zero, positive and malformed counters. Version 1 accepts absent or zero cache counts. Version 2 requires both counts, even when zero. Unknown fields in budget records are rejected. Extra provider metadata cannot supply missing known counters. An unpriceable report cannot release a proposal. A fresh inquiry can only test eligibility for another request. It performs no dispatch.

The replay cut includes two requests with equal inclusive input and rounded charge. Swapping their read and write counters preserves the totals. The per-effect check rejects the swap. The display cut compares 81 pairs of attempt shapes. Ratios use exact numerator and denominator pairs. A zero denominator denotes an unknown ratio.

These checks assume correct identity comparisons, bounded integer decoding, exclusive ledger ownership, stable storage and accurate observations at each durability boundary. [Quota](Quota.tla) covers two holders. The finite model does not establish Rust equivalence, filesystem crash semantics, endpoint eligibility, cache hits, provider prices or invoices. No AWS credentials or service calls are used.

The [paired report](BedrockBudget.report.json) records 1,829 generated states, 987 distinct states and maximum depth 8 per engine. TLC and tla-ts check 30 invariants and termination under weak fairness. The [driver](check_bedrock_budget.py) requires 80 mutations to fail on the designated rule and 39 reachable examples to match their shortest trace lengths, counting the initial state. These results are separate from the historical release totals.

Audit the saved reports from the repository root. For a new run use the [locked engines](#run-locally) and set `TLC` to the pinned JAR.

```sh
python3 -ISB formal/check_bedrock_budget.py --audit
python3 -ISB formal/test_bedrock_budget.py
python3 -ISB formal/check_bedrock_budget.py --tlc-jar "$TLC" --jobs 2 --out /tmp/new-bedrock-budget.json
python3 -ISB formal/check_bedrock_budget.py --audit /tmp/new-bedrock-budget.json
```

## Earlier terminal task preview

The [interactive task model](../experiments/terminal/goal/model/README.md) covers the earlier two-approval workflow for local file selection, automatic work and human review. Its driver shares both pinned checkers with the release suites. The development checks run separately from the historical reports.

## Alpha.9 model coverage

Run `python3 -EsB scripts/audit_formal9.py` from the repository root to replay the saved checks. Each engine checked the same specifications. The audit requires agreement on every mutation, reachable example and trace length, then counts each model once.

| Scope | Distinct states | Rejected mutations | Reachable examples |
| --- | ---: | ---: | ---: |
| [Alpha.8 suite](#alpha8-model-coverage) | 15,114 | 575 | 324 |
| [Client interruption, task outcome and delivery](../experiments/terminal/delivery/model/README.md) | 220 | 14 | 13 |
| [Whole-pack preview](../experiments/addons/pack-preview/README.md) | 1,053 | 12 | 6 |
| [Grouped searches in Code Mode](../experiments/addons/grouped-search/model/README.md) | 1,050 | 20 | 10 |
| [Historical claims after a checker upgrade](../experiments/sessions/upgrade/model/README.md) | 40 | 40 | 15 |
| Combined across 51 bounded models | 17,477 | 661 | 368 |

These finite examples describe policies. They cannot prove the executable correct. The [private search history](../experiments/search/frozen/model/README.md) and [speculative read window](../experiments/search/leaf-window/model/README.md) experiments have separate results outside the release counts.

## Alpha.8 model coverage

Run `python3 -EsB scripts/audit_formal8.py` from the repository root to check the saved results offline. The audit compares the paired reports from tla-ts 0.0.24 and TLC 1.8.0, checks the source and configuration digests, and verifies the reviewed drivers and records. Neither engine runs during this audit.

| Scope | Distinct states | Rejected mutations | Reachable examples |
| --- | ---: | ---: | ---: |
| [45 models carried forward from alpha.7](../evidence/alpha7/formal.json) | 14,337 | 523 | 306 |
| [MCP profile checks and task authorization](../experiments/addons/preflight/model/README.md) | 220 | 27 | 11 |
| [Session page identity and disclosure](../experiments/sessions/model/README.md) | 557 | 25 | 7 |
| Combined across 47 bounded models | 15,114 | 575 | 324 |

Each model contributes its distinct states once. The totals count separate state spaces. The recorded trace replay covers 20 files and 234 states separately. The [frozen search experiment](../experiments/search/frozen/model/README.md) contributes a separate 241 states, 19 rejected mutations and five examples.

Use the instructions for each linked model and the baseline below for a fresh exploration. Both supplemental models test termination under weak fairness. They take authority, durable storage and identity checks as observations. Runtime tests must establish how the Rust process obtains those observations.

## Run locally

Use Node.js, npm and Python 3.11 or later. Run these commands in the `formal` folder.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run quick
npm run check
```

For a second implementation, use an independently obtained official TLA+ tools 1.8.0 JAR with SHA-256 `b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7`. The script checks the digest before launching Java.

```sh
python3 check.py --tlc-jar /absolute/path/tla2tools.jar --out report.json
```

For bounded parallel checks, pass `--jobs 2` or `--jobs 3`. The default is one and the maximum is four. Each job launches an independent checker with a fresh input directory, one search worker and its own 150-second timeout. Leave space for each process, including runtime and stack overhead beyond the 768 MiB Node or 512 MiB Java heap limit. The driver stops submitting new checks on failure. Only the main thread collects results. A failed check never produces a new success report.

On HotSpot, `--tier1` limits the compiler to its first tier for short TLC processes. It is optional, requires `--tlc-jar` and leaves the Node command unchanged. Test locally with `python3 bench_tlc.py /path/to/tla2tools.jar --model BoltAgent --pairs 6 --out samples.json`. A [six-pair ScanBinding run](../evidence/development/tlc-scan-tuning.json) took 9.07 s median using ordinary HotSpot compilation and 4.69 s capped. The [larger BoltAgent run](../evidence/development/tlc-agent-tuning.json) measured 6.23 s and 3.46 s respectively. Both used OpenJDK 21.0.13, one warmup per variant and random paired order on CPU 3 of a shared x86-64 Linux VM. A separate checker was active during part of the first trial. The raw files include child CPU times and affinity from the development driver. Fresh trials use wall time on all platforms. These small samples support a local option only. A three-job run with the tier cap completed all 84 ScanBinding and SharedPool checker processes in 101.318 seconds and yielded the identical serialized report to the default serial run. The scheduler tests check ordered reporting through one writer, bounded submission and stopping on failure.

```sh
python3 test_driver.py
python3 check.py --jobs 3 --tier1 --tlc-jar /path/to/tla2tools.jar --out bounded.json
```

The [alpha.7 report](../evidence/alpha7/formal.json) covers 45 finite models. Both engines agreed on 14,337 distinct states, detected the expected invariant violation in each of 523 deliberately weakened variants and reached 306 named witnesses. The separate replay covered 20 recorded traces and 234 states. Both engines rejected a duplicate baseline and a forged verdict. This is bounded model evidence. It does not prove that a Rust executable or operating system implements every transition.

Run `python3 -EsB formal/audit.py` from the repository root for a fast offline check of the saved results, model inputs, coverage, expected rules and recorded trace projection. This check needs neither Node nor Java and makes no inference or network requests. To generate fresh evidence, use both checkers as shown above.

The [earlier development report](../evidence/development/formal-bounded.json) was collected with the three-job command above. Across the 20 finite models both checkers agreed exactly on 10,946 distinct states, 183 rejected changes and 100 reachable witnesses. They also agreed on the separate 234-state replay of 20 traces and its two rejection controls. The run took 913 seconds on the shared Linux host while a release build was active. This establishes agreement for these inputs. It cannot determine a speedup or establish that the Rust implementation refines the models.

The earlier [alpha.6 report](../evidence/alpha6/formal.json) includes engine versions, model and configuration digests, finite graph sizes, expected invariant violations and replay results. Neither checker invokes Codex, a project test, Docker or a guest. Each model runs in an isolated temporary directory. The quick run skips deliberately broken models and reachability probes. For a short development run, `python3 check.py --model SignIn --model Direct` checks the ordinary login and direct grant decisions with their negative controls. Repeat `--model` to select more than one. Omit this filter for release evidence.

The [additional two-engine report](../evidence/development/controls.json) covers Quota, ReviewGate and Retention. Both engines must reject each of 23 deliberately changed guards for the named invariant and reach 13 specified witnesses. The models abstract provider replies, locks, storage, source parsing and human decisions. They check finite transition systems. They do not establish implementation equivalence, operating system guarantees or provider invoices.

The [cleanup and inverse report](../evidence/development/publication-guard.json) checks post-crash guest reconciliation and inert export. Each engine must reach ten outcomes and reject 27 individual changes to the guards. `Cleanup` begins with a validated unresolved guest receipt. A possible previous removal has a durable intent. An absent guest by itself cannot settle a lost creation reply. `Inverse` distinguishes making a pair before a change from observing the installed revision later. Its barrier models the final readback, authorization, destination and source checks together. Mutation probes test the distinction between a receipt for the forward change and evidence about the inverse. Actual directory races, faithful daemon replies, disk persistence and the patch parser need implementation checks.

The [session report](../evidence/development/session-model.json) covers 83 abstract states. Both engines reject eleven separate broken guards and reach six completion and failure outcomes. The model treats file identity, the durability barrier, policy enforcement and receipt integrity as external predicates. Platform tests must establish how NymCode obtains those inputs.

The [task launcher report](../evidence/development/task-launcher.json) covers two starts with a decision in between. Both checkers reject all 11 weakened guards and reach eight witnesses. A task can carry an unresolved provider charge and an unresolved launcher at the same time. Reporting a clean stop or a changed identity is an external observation in this model. Verify those observations separately against the real runner.

The [scan and memory report](../evidence/development/scans-pool.json) checks the handoff from live investigation to sealed tasks and cooperation between three local controllers. Each engine must also reject 27 intentionally weakened controls and demonstrate 13 selected outcomes. Exact identity, disclosure, authority, host headroom and lock behavior enter as modeled observations. A released scheduler lease says nothing about settlement of a remote effect. This model cannot enforce aggregate operating system memory limits.

The [principal report](../evidence/development/continuation-principal.json) checks continuity for saved ChatGPT and Bedrock tasks and the offline review path. Both engines explore 70 states, reject 13 modified guards and reach eight outcomes. The [filtered scan report](../evidence/development/filtered-scan.json) covers revisions with the same current paths but different filters and invalidation of old page cursors. The [repair protocol fixture](../evidence/development/repair-search.json) and the [ChatGPT principal fixture](../evidence/development/principal.json) exercise the corresponding controller paths with synthetic accounts. The models abstract identity matching, memory, authority and durable storage. A model result cannot establish a live account's eligibility, the AWS principal behind a key or a provider's final bill.

## What the models check

| Model | State and decisions | Bounds |
| --- | --- | --- |
| [AddonAuthority](AddonAuthority.tla) | Require explicit selection, current inputs and policy. Restrict Code Mode and extensions to approved queries. Separate advice from independent grading. Require a durable intent and a one-use grant for MCP. A lost reply blocks retry and verification. | 208 states at depth 8. One skill, local query or MCP call and one repeat request. The model abstracts pin comparisons, screening, storage and the independent grade. |
| [SelectFile](SelectFile.tla) | Narrow a live tree to one eligible file. Preserve test protection, grant limits and pins. Require the exact whole-file identity again at dispatch. | [133 states](../evidence/development/select-file.json) at depth 5. One tree member, one preview and the first later task. Path resolution and file identity are abstract predicates. |
| [PickGroup](PickGroup.tla) | Narrow one directory to two exact ranges, preserving per-file permissions. All requested files must stay pinned and current. | [179 states](../evidence/development/pick-group.json) at depth 5. One repeated path or two files and the first submission without new grants. |
| [ReviewNote](ReviewNote.tla) | Check fresh confirmation, exclusive creation, complete inputs and readback for a personal review. Neither failed checks nor publication rights change. | [190 states](../evidence/development/review-note.json) at depth 7. Abstract single-fault withdrawal. A lost acknowledgement may leave the intended decision saved. |
| [SearchPick](SearchPick.tla) | Reuse a complete live search for a narrower preview. Require the same tree, policy and sealed lines, with no model request. | [105 states](../evidence/development/search-pick.json) at depth 4. Two terms and two exact locations, including one repeated line. |
| [RetryOrder](RetryOrder.tla) | Try a failed regression first for one edit. Reserve all starts, reject incomplete observations and return a full grade in the declared order. | [103 states](../evidence/development/retry-order.json) at depth 5. Three files, six prior outcomes and two guest allowances. |
| [LocalStop](LocalStop.tla) | Stop a disconnected local client between evaluation batches, discard incomplete proposals and require a fresh callback on reconnect. | [86 states](../evidence/development/local-stop.json) at depth 12. Two prompt batches and one token. An in-flight native call must eventually return. |
| [Activation](activation/README.md) | Restart a cancelled CPU model load only on a new authenticated request with a complete digest and known cleanup. | [111 states](activation/Activation.report.json) at depth 13. [Separate checker and controls](activation/check_activation.py). |
| [LocalReset](LocalReset.tla) | Keep CPU cancellation latched, discard even a late text reply and require synchronization, memory clearing and reset before a new client. A failed reset stops the peer. | [65 states](../evidence/development/local-reset.json) at depth 8. One callback, one native return and one reconnect. Native implementation and polling latency remain outside the model. |
| [WitnessChoice](WitnessChoice.tla) | Limit one missing expectation to a developer answer on the reviewed input. Preserve typed null and invalidate an answer on a changed contract or forgotten question. | [68 states](../evidence/development/witness-choice.json) at depth 6. One gap and one answer. File and answer identity are abstract predicates. |
| [ExportPrompt](ExportPrompt.tla) | Show the full review, bind one fresh response to the same package and parent, check exclusive creation and withhold completion after incomplete output. | [41 states](../evidence/development/export-prompt.json) at depth 10. Two payloads represent the forward and inverse parts. The model assumes trusted input, a retained directory handle and reliable completion sync. |
| [LargeFile](LargeFile.tla) | Only a fresh explicit pin may request the older format. Both observations must agree even when the second file happens to match the old request. A cursor must match the current format. |
| [RecentLookup](RecentLookup.tla) | Require a fresh complete walk, exact prior scope, matching names for page turns and an independent second observation after change. | [471 states](../evidence/development/recent-lookup.json) at depth 5. One prior terminal observation and one new lookup with a final permission check. |
| [GroupRejection](GroupRejection.tla) | Reserve all starts, finish a failing file before stopping, preserve the previous inventory and require all current results for acceptance. | [291 states](../evidence/development/group-rejection.json) at depth 7. A three-file group, one retained result and one fresh candidate. The final gate abstracts exact comparison, revocation and durable cleanup. |
| [EarlyReject](EarlyReject.tla) | A fresh source contradiction may reject a revision before a guest starts. Retain required earlier observations on regrade and require the full current inventory for acceptance. | One revision, two phases, four source and four prior states, six guest outcomes and a replay check. [Both checkers](../evidence/development/early-reject-model.json). |
| [Principal](Principal.tla) | Require the original owner or exact Bedrock key before restoring a patch, reconfirm before dispatch and preserve an unacknowledged request. | One saved task, one subsequent invocation, at most one model effect. |
| [LivePage](LivePage.tla) | Compare a continuation to a preceding live observation. Consume the cursor on every outcome. Recheck grants, full input, screening and release. | [118 states](../evidence/development/live-page.json) at depth 8. One initial view and up to two continuations. A supplied pin or listing cannot issue a live cursor. |
| [ScanBinding](ScanBinding.tla) | Protect later pages, keep the reviewed revision and check access, content, identity, directory absence and late changes before dispatch. | One live file or tree scan and one task. 194 states at depth 5. |
| [SharedPool](SharedPool.tla) | Serialize admission, count a resident peer and a single margin, respect the lowest ceiling, reject unknown samples and keep recovery separate. | Three controllers, one gate, six admission outcomes and controller exit or crash. 1,092 states at depth 10. |
| [Session](Session.tla) | Check the prior task, authority and writer lease. A new effect requires a durable start and task reference. Recovery copies no grants and replays no effects. | One prior turn, one attachment, one effect and one restart. |
| [Cleanup](Cleanup.tla) | Require an exact observed invocation and current approval to remove one stopped or unused guest. Confirm absence of ID and effect on the original engine. | One observation, one removal, an optional prior intent. 79 states at depth 8. |
| [PathChange](PathChange.tla) | Bind an explicit private file operation to its exact input, evaluate absence and an adjacent condition, and produce only an inert inverse on an exact postimage. | [294 states](../evidence/development/path-change.json) with one source and a preserved neighbor. Empty files, missing evidence, failed batches, aliases and a replaced parent are distinct. |
| [OrderedPages](OrderedPages.tla) | Research only. A two-page reader carries split text forward and consumes each fresh byte once. It must drain pending work before returning. | Three overlapping windows. [32 states](../evidence/development/ordered-pages.json) at depth 12. |
| [EnginePin](EnginePin.tla) | Require the same engine at creation, before disclosing source and when confirming teardown. A logical or older unbound intent grants no removal right. | One physical guest or recovery observation. [103 states](../evidence/development/engine-pin.json) at depth 7. |
| [GateWait](GateWait.tla) | Allow short accounting contention. Recheck the gate, deadline, cancellation, reservations, margin and headroom after a wait. | One waiter, one other reservation and two retry opportunities. 63 states at depth 7. |
| [FrameBudget](FrameBudget.tla) | Admit a durable intent only when a record slot is free. Charge the encoded body, header and checksum before writing. Refuse dispatch after a short write or failed sync. | Five chunk sequences, seven remaining byte counts, two slot states and three storage outcomes. [212 states](../evidence/development/frame-budget.json) at depth 5. |
| [PatchCursor](PatchCursor.tla) | Preserve old and new line positions at repeated lines, across unchanged runs and through empty-sided edits. A supplied offset mismatch always blocks. | [111 states](../evidence/development/patch-cursor.json) at depth 9. Five fixed examples with generated or imported operations, incomplete data, wrong preimages and wrong results. |
| [Inverse](Inverse.tla) | Match the correct revision and round-trip the pair before writing artifacts. Only complete packages can receive a marker. | Three or six parts, one final barrier. 82 states at depth 12. |
| [Acknowledgement](Acknowledgement.tla) | Keep usage unresolved until item order, terminal signal, EOF and exit agree. Account for complete invalid proposals. Check action authority separately. | One intent, seven item cases and four exit types. [681 states at depth 7](../evidence/development/ack-guidance.json). |
| [Guidance](Guidance.tla) | Include a hint only if selected, current and affordable. Limit each failure class to one intervention. Stop after a revocation, acceptance, stall or exhausted decisions. | One representative failure class, three settings and four decisions. [273 states at depth 10](../evidence/development/ack-guidance.json). |
| [Regrade](Regrade.tla) | Check a retained revision without a model. Require the original cases, matching repeated observations and a complete fresh grade. | One selected patch, one larger contract, drift, revocation and missing evidence. [30 states at depth 9](../evidence/development/regrade.json). |
| [ExtendedFork](ExtendedFork.tla) | Repair a selected revision under additional development cases. Compare original observations before a decision and keep the seed check after editing. | One fork, one decision, fresh budget and authorization, old evidence, revocation and sync failure. [31 states at depth 8](../evidence/development/extended-fork.json). |
| [TaskLauncher](TaskLauncher.tla) | Keep a separate durable hold on a stopped launcher during a model decision. Check each start and require confirmed removal before delivery. | Two cold starts, one decision, lost reply, crash, revocation, drift and failed cleanup. 95 states at depth 15. |
| [Launcher](Launcher.tla) | Durable group intent, one record per execution, current authority, proven stop before another member and confirmed teardown before delivery. | Two members, six admission conditions, five report states and interruption. [128 states at depth 12](../evidence/development/launcher-formal.json). |
| [Quota](Quota.tla) | Reserve before dispatch, charge once, keep ambiguous costs outstanding and require fresh authority. | Two sequential holders and a three-unit planning ceiling. 66 states at depth 17. |
| [ReviewGate](ReviewGate.tla) | Bind a preview to the complete import set and policy, reproduce the baseline and withhold mismatched or incomplete deliveries. | One operation, seven approval conditions and five check outcomes. 46 states at depth 7. |
| [Retention](Retention.tla) | Preview-bound maintenance, reader exclusion and branch or recovery holds. Revoke before removing proposals. | Three ages, seven change classes, one reader, interrupted redaction and revocation. 213 states at depth 6. |
| [BoltAgent](BoltAgent.tla) | Investigation, private edits and independent verification. Covers an intent before dispatch, a pending or unknown response, stale sources, revocation, exhausted allowances, failed checks, fresh handles and a durable delivery step. | One serial task with at most five decisions and two candidate revisions. 5,616 distinct states at depth 27. |
| [PrivateFork](PrivateFork.tla) | Starting a new task from inert bytes. Checks authorization, checks re-established on the new task, budget charged for import, no revived handles, no acceptance of a previously failing revision on a green rerun. | Five parent states, five grant and input conditions, one or two edits. 322 distinct states at depth 10. |
| [CleanBoot](CleanBoot.tla) | Fresh VM identities for both checks, immutable input-free startup, complete frames, entropy refresh and a final scope comparison. A same-size byte edit counts as a change. | Two instances, three image states, four frame states and one possible source or authority change. 227 distinct states at depth 12. |
| [Flush](Flush.tla) | A successful pure check can share the next sync. Guest checks and failures sync immediately. Dispatch, revision installation and delivery require their own durability barriers. A surviving final frame cannot repair a hole. | Three observation classes, three following barriers and a crash at any boundary. 156 distinct states at depth 10. |
| [Citation](Citation.tla) | Optional single-hit search during [attached investigations](../docs/FILE_TOOLS.md). The result needs an explicit attached request, one short unambiguous match and a fresh selection. A second file can invalidate uniqueness. | Two files, five match shapes, four request modes and four changes. 1,200 distinct states at depth 6. |
| [GroupRead](GroupRead.tla) | Validate an entire read request, reserve control capacity, flush each page before the next decision, then recheck the source selection. | Two files, three pages, a two-page queue, three routes, five selection shapes, three size outcomes and five source changes. 118 distinct states at depth 11. |
| [ReadBarrier](ReadBarrier.tla) | Local investigations can combine three journal frames into one file and directory sync. Recheck after client input, withdraw failed deliveries and require a full fresh read after restart. | Three task classes, six freshness signals and restart from any recoverable prefix. 185 distinct states at depth 10. |
| [SignIn](SignIn.tla) | Local status, interactive sign-in, a fresh standalone repair and model-free or attached paths. For an ordinary login, an interactive signed-out profile can launch the browser or request a link. Recheck the grant after authorization and after a reproduced failure. | Six paths, three terminal contexts, four observed grant states, four possible login exits. 88 distinct states at depth 5. |
| [Direct](Direct.tla) | The callback binds an issued registration. Identity verification precedes grant use. Rotation records intent before sending, and a second process must see the same session. Identity and persistence are abstract outcomes. | New or returning registration, five callback cases, seven identity outcomes, two lock holders and one possible renewal. 111 distinct states at depth 9. |
| [AgentReplay](AgentReplay.tla) | Compares selected successful JSON Lines and MCP sessions with the modeled transitions, verdict and counts. | Twenty recorded cases in [recorded.py](recorded.py) with 234 distinct replay states. Includes the same stale-link repair through an attached session, a scripted correction and a model-free diff, plus a read-only investigation. |

The 44 state models cover 14,129 distinct states across their separate bounded graphs. Each checks that the controller reaches a terminal state under weak fairness of its next transition. Waiting for a service is abstracted as a response or a failure. These runs do not prove that an operating system or provider will respond.

`check.py` deliberately weakens 504 guards. The suite requires each modified model to violate its named invariant. A parse error or a deadlock fails the control. 297 separate probes require examples such as a successful repair, unresolved charge, late revocation and a draft checked without inference. The startup probes cover two clean executions, refusal before execution when reseeding fails and withholding a result after a late byte change. The flush probes exercise a deferred sync, loss of a provisional observation and intact delivery. The citation probes cover a single match, an overlapping literal and a late change to a peer file. The group probes cover complete delivery, denial of the last file, interruption and an unread neighbor changing. The receipt model covers file sync, name sync and replay errors under the writer lock. Its withdrawal transition assumes successful truncation and recovery sync. A crash before withdrawal can leave a visible prefix, and a second storage fault can make recovery uncertain. [Linux injections](../evidence/alpha6/barriers.json) exercise single errors in the actual controller. The sign-in probes cover existing profiles, unconfirmed login, both interactive flows, an invalidated login during testing and a signed-out task that avoids a guest. The SignIn model ends at eligibility for the first decision. Direct covers identity checks, separate consent, a shared renewal, lost acknowledgement and a replaced account. It assumes exclusive locking and atomic replacement. A local status cannot prove live entitlement or quota. Two negative replay controls insert a duplicate baseline and a forged verdict.

## What remains outside the model

LargeFile treats the content and metadata comparison for each format as an observation. It checks selection, revalidation and disclosure decisions for one large file. It does not model a filesystem or hash internals. The [Rust integration tests](../tests/source/scan.rs) compare streaming and whole-file identities, exercise retained and stale revisions, and check that a bad byte outside a preview still blocks disclosure.

OrderedPages models the [experimental two-page handoff](../experiments/search/page-worker.patch) as an ordered sequence of seven distinct bytes. The checker sees the same sequence when the next window is screened before or after the previous one is consumed. The model treats file identity and screening as external observations. The experiment took longer in complete large reads, so NymCode keeps the single-threaded reader.

EnginePin assumes an honest local daemon, an immutable image and one accurate observation per probe. It distinguishes a launch with a full ID, a missing creation reply, a stopped container under an exact recovery approval, a historical unbound dispatch and a logical start. An eligible result here can proceed to grading. Only the independent checker can accept it. The [launcher](../src/guest/launcher.rs) separately inspects the stopped invocation. [Cleanup](Cleanup.tla) models a prior removal intent that can explain a missing container. EnginePin starts without that proof.

GateWait treats a brief sleep as an opportunity for the machine to change. A released lock may leave a new reservation behind. The [bounded report](../evidence/development/gate-wait.json) checks 12 changes to the wait and admission rules and reaches eight cases, including admission on the final try and refusal after a gate replacement. [SharedPool](SharedPool.tla) separately covers competing ceilings and stale leases. The models assume reliable observations of time, locks and memory. The [Rust tests](../src/store/pool.rs) cover cancellation, gate replacement on Unix and bounded pauses. The real implementation allows up to 16 further attempts within 32 ms.

FrameBudget abstracts one sync-required journal intent into units of encoded data. It checks the boundary before each chunk and treats an incomplete physical write and an uncertain sync as different outcomes. The model assumes accurate byte counts. The [Rust frame tests](../src/store/frames.rs) cover escaping, refusal during serialization, the actual last byte, the 192-record cutoff and the unchanged file on quota exhaustion. The [flush model](Flush.tla) covers ordering across multiple records.

PatchCursor uses one symbol per complete line and a fixed destination. This model checks replay of a known change. It assumes the byte comparison and the mapping between byte offsets and line numbers. The [Rust tests](../src/edit/tests.rs) exercise those assumptions separately, including 15,750 ordered pairs with repeated lines. The [Git checks](../scripts/check_undo.py) exercise real patch consumers.

The tests cover bounded abstractions. The Rust implementation, authentication, timekeeping, filesystem and memory behavior, kernel isolation, actual patch semantics and provider internals are outside that proof. The replay projector checks source and evidence identities before emitting finite labels. It reconstructs abstract steps between public events. Private dispatch intent and disk sync details need separate fault tests. Unsuccessful executions remain in the implementation tests and are not counted as successful replay coverage.

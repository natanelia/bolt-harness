# Checking the controller with TLA+

Bolt's TLA+ models describe decisions the harness makes even when a model returns invalid or misleading output. Run the same specifications with the locked `tla-ts` package and, optionally, the Java TLC checker.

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

The earlier [alpha.6 report](../evidence/alpha6/formal.json) includes engine versions, model and configuration digests, finite graph sizes, expected invariant violations and replay results. Neither checker invokes Codex, a project test, Docker or a guest. Each model runs in an isolated temporary directory. The quick run skips deliberately broken models and reachability probes. For a short development run, `python3 check.py --model SignIn --model Direct` checks the ordinary login and direct grant decisions with their negative controls. Repeat `--model` to select more than one. Omit this filter for release evidence.

The [additional two-engine report](../evidence/development/controls.json) covers Quota, ReviewGate and Retention. Both engines must reject each of 23 deliberately changed guards for the named invariant and reach 13 specified witnesses. The models abstract provider replies, locks, storage, source parsing and human decisions. They check finite transition systems. They do not establish implementation equivalence, operating system guarantees or provider invoices.

The [cleanup and inverse report](../evidence/development/publication-guard.json) checks post-crash guest reconciliation and inert export. Each engine must reach ten outcomes and reject 27 individual changes to the guards. `Cleanup` begins with a validated unresolved guest receipt. A possible previous removal has a durable intent. An absent guest by itself cannot settle a lost creation reply. `Inverse` distinguishes making a pair before a change from observing the installed revision later. Its barrier models the final readback, authorization, destination and source checks together. Mutation probes test the distinction between a receipt for the forward change and evidence about the inverse. Actual directory races, faithful daemon replies, disk persistence and the patch parser need implementation checks.

The [session report](../evidence/development/session-model.json) covers 83 abstract states. Both engines reject eleven separate broken guards and reach six completion and failure outcomes. The model treats file identity, the durability barrier, policy enforcement and receipt integrity as external predicates. Platform tests must establish how Bolt obtains those inputs.

## What the models check

| Model | State and decisions | Bounds |
| --- | --- | --- |
| [Session](Session.tla) | Check the prior task, authority and writer lease. A new effect requires a durable start and task reference. Recovery copies no grants and replays no effects. | One prior turn, one attachment, one effect and one restart. |
| [Cleanup](Cleanup.tla) | Require an exact observed invocation and current approval to remove one stopped or unused guest. Confirm absence of ID and effect on the original engine. | One observation, one removal, an optional prior intent. 79 states at depth 8. |
| [Inverse](Inverse.tla) | Match the correct revision and round-trip the pair before writing artifacts. Only complete packages can receive a marker. | Three or six parts, one final barrier. 82 states at depth 12. |
| [Acknowledgement](Acknowledgement.tla) | Keep usage unresolved until item order, terminal signal, EOF and exit agree. Account for complete invalid proposals. Check action authority separately. | One intent, seven item cases and four exit types. [681 states at depth 7](../evidence/development/ack-guidance.json). |
| [Guidance](Guidance.tla) | Include a hint only if selected, current and affordable. Limit each failure class to one intervention. Stop after a revocation, acceptance, stall or exhausted decisions. | One representative failure class, three settings and four decisions. [273 states at depth 10](../evidence/development/ack-guidance.json). |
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

All fifteen state models check that the controller reaches a terminal state under weak fairness of its next transition. Waiting for a service is abstracted as a response or a failure. These runs do not prove that an operating system or provider will respond.

`check.py` deliberately weakens 145 guards. The suite requires each modified model to violate its named invariant. A parse error or a deadlock fails the control. Eighty-one separate probes require examples such as a successful repair, unresolved charge, late revocation and a draft checked without inference. The startup probes cover two clean executions, refusal before execution when reseeding fails and withholding a result after a late byte change. The flush probes exercise a deferred sync, loss of a provisional observation and intact delivery. The citation probes cover a single match, an overlapping literal and a late change to a peer file. The group probes cover complete delivery, denial of the last file, interruption and an unread neighbor changing. The receipt model covers file sync, name sync and replay errors under the writer lock. Its withdrawal transition assumes successful truncation and recovery sync. A crash before withdrawal can leave a visible prefix, and a second storage fault can make recovery uncertain. [Linux injections](../evidence/alpha6/barriers.json) exercise single errors in the actual controller. The sign-in probes cover existing profiles, unconfirmed login, both interactive flows, an invalidated login during testing and a signed-out task that avoids a guest. The SignIn model ends at eligibility for the first decision. Direct covers identity checks, separate consent, a shared renewal, lost acknowledgement and a replaced account. It assumes exclusive locking and atomic replacement. The current suite has 9,591 distinct states across 17 models, excluding trace replay. A local status cannot prove live entitlement or quota. Two negative replay controls insert a duplicate baseline and a forged verdict.

## What remains outside the model

The tests cover bounded abstractions. The Rust implementation, authentication, timekeeping, filesystem and memory behavior, kernel isolation, actual patch semantics and provider internals are outside that proof. The replay projector checks source and evidence identities before emitting finite labels. It reconstructs abstract steps between public events. Private dispatch intent and disk sync details need separate fault tests. Unsuccessful executions remain in the implementation tests and are not counted as successful replay coverage.

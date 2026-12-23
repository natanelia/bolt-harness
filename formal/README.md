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

The checked-in [report](../evidence/model-check.json) includes engine versions, model and configuration digests, finite graph sizes, expected invariant violations and replay results. Neither checker invokes Codex, a project test, Docker or a guest. Each model runs in an isolated temporary directory. The quick run skips deliberately broken models and reachability probes.

## What the models check

| Model | State and decisions | Bounds |
| --- | --- | --- |
| [BoltAgent](BoltAgent.tla) | Investigation, private edits and independent verification. Covers an intent before dispatch, a pending or unknown response, stale sources, revocation, exhausted allowances, failed checks, fresh handles and a durable delivery step. | One serial task with at most five decisions and two candidate revisions. 5,616 distinct states at depth 27. |
| [PrivateFork](PrivateFork.tla) | Starting a new task from inert bytes. Checks authorization, checks re-established on the new task, budget charged for import, no revived handles, no acceptance of a previously failing revision on a green rerun. | Five parent states, five grant and input conditions, one or two edits. 322 distinct states at depth 10. |
| [CleanBoot](CleanBoot.tla) | Fresh VM identities for both checks, immutable input-free startup, complete frames, entropy refresh and a final scope comparison. A same-size byte edit counts as a change. | Two instances, three image states, four frame states and one possible source or authority change. 227 distinct states at depth 12. |
| [Flush](Flush.tla) | A successful pure check can share the next sync. Guest checks and failures sync immediately. Dispatch, revision installation and delivery require their own durability barriers. A surviving final frame cannot repair a hole. | Three observation classes, three following barriers and a crash at any boundary. 156 distinct states at depth 10. |
| [AgentReplay](AgentReplay.tla) | Compares selected successful JSON Lines and MCP sessions with the modeled transitions, verdict and counts. | Seventeen recorded cases in [recorded.py](recorded.py) with 198 distinct replay states. These include both versions of a rejected edit followed by a successful correction and a read-only investigation on the preview. |

The first four models check that the controller reaches a terminal state under weak fairness of its next transition. Waiting for a service is abstracted as a response or a failure. These runs do not prove that an operating system or provider will respond.

`check.py` deliberately weakens 31 guards. The suite requires each modified model to violate its named invariant. A parse error or a deadlock fails the control. Fifteen separate probes require examples such as a successful repair, unresolved charge, late revocation and a draft checked without inference. The startup probes cover two clean executions, refusal before execution when reseeding fails and withholding a result after a late byte change. The flush probes exercise a deferred sync, loss of a provisional observation and intact delivery. Two negative replay controls insert a duplicate baseline and a forged verdict.

## What remains outside the model

The tests cover bounded abstractions. The Rust implementation, authentication, timekeeping, filesystem and memory behavior, kernel isolation, actual patch semantics and provider internals are outside that proof. The replay projector checks source and evidence identities before emitting finite labels. It reconstructs abstract steps between public events. Private dispatch intent and disk sync details need separate fault tests. Unsuccessful executions remain in the implementation tests and are not counted as successful replay coverage.

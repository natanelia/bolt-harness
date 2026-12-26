# What does an MCP profile check establish?

A developer checks a reviewed MCP profile before starting a coding task. The tool list matches. The server then changes its schema. Can the task still send the approved arguments? The [model](ProfilePreflight.tla) requires a fresh connection and a fresh inventory for the task. The earlier match supplies no authority. A task may also start without a probe.

## Decisions under test

| Decision | Required behavior | Implemented in |
| --- | --- | --- |
| Probe | Authorize each of three discovery messages. Withhold raw profile arguments. Return the binding and digest only after a complete inventory, eligible tool and final authority check. | [Probe and profile](../../../../src/addons/peer.rs), [transport](../../../../src/addons/channel.rs) |
| Start a task | Require separate authorization, an exact alias and a fresh endpoint. Consume the endpoint and record durable intent before contacting the peer. | [Task controller](../../../../src/agent.rs), [one-use handle](../../../../src/addons/peer.rs) |
| Invoke | Check the new inventory against the pin. Reject missing tools and conflicting hints. Recheck permissions and send only fixed arguments. | [Inventory and invocation](../../../../src/addons/mcp.rs) |
| Settle | Treat an uncertain send or missing acknowledgement as pending. A successful recorded reply can supply advice under current permissions. Exhaustion of the connection prevents a second call. | [Task controller](../../../../src/agent.rs), [MCP contract](../../../../docs/MCP_CLIENT.md#limits-and-recovery) |

The [configuration](ProfilePreflight.cfg) checks 12 invariants and termination under weak fairness. The [driver](verify.py) also corrupts one decision at a time and demands a counterexample to a specific invariant. To demonstrate that an example is reachable, it asks the checker to prove that state unreachable and requires a counterexample. The examples cover a skipped probe, revocation after initialization, a changed inventory after a successful check, a crash after durable intent and a lost reply after one call.

The [tla-ts 0.0.24](report.json) and [TLC 1.8.0](report-tlc.json) runs each generated 409 states, with 220 distinct states at depth 14. The reports agree on all tested outcomes and counterexample lengths. All 27 deliberate mistakes violated their expected invariant, and all 11 examples were reachable.

## Reproduce from the source root

Use Python 3.11+, Node.js and the locked `tla-ts` dependency in `formal`. For the optional second run, use the pinned [TLC installation](../../../../formal/README.md#run-locally).

```sh
LAB=experiments/addons/preflight/model
python3 -ISB "$LAB/verify.py"
python3 -ISB "$LAB/verify.py" --tlc-jar /absolute/path/to/tla2tools.jar
```

The model bounds one optional probe and one task under a trusted launcher. Each discovery step represents one complete outbound frame. Each gate represents the controller’s decision for that operation, including project authorization, policy and profile checks. A denied probe ends the scenario. A failed pre-call exchange assumes a known absence of tool invocation and successful settlement. The restart case conservatively holds an intent even before any observed call. The final review gate abstracts whether the controller may release advice.

This checks the decision rules in isolation. The model assumes correct profile comparison, screening, frame decoding and durable storage outcomes. It cannot prove Rust behavior, authenticate a service, detect every sensitive argument or establish that a remote tool is read-only. For actual Unix socket exchanges run the [profile fixture](../../../../scripts/check_mcp_profile.py). The separate [add-on authority model](../../../../formal/AddonAuthority.tla) covers independent verification.

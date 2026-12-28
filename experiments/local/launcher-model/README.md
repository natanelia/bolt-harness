# Opening a local chat and changing permissions

Bolt Local 0.2.0 can open a saved chat before starting Python. After a message, changing permissions can preserve the eligible prefix while changing what the decoder offers next. A cache hit grants no file or command access.

The [TLA+ model](LazyPeer.tla) checks three finite parts of that behavior. Each starts from a representative state. The earlier [local cancellation](../../../formal/LocalStop.tla), [reset](../../../formal/LocalReset.tla) and [Sandboxed chat](../../../formal/SandboxedChat.md) models cover other boundaries.

| Part | State transitions | Implementation |
| --- | --- | --- |
| Saved-profile launch | Validate the selected profile, parent and model metadata. Changing permissions at the idle Rust prompt sends no request. Only the controller's PID and UID can activate the matching Python bridge. A valid connection can start Python before the first complete authenticated frame. | [Rust launcher](../../../integrations/local/native/src/main.rs) and [Python worker](../../../integrations/local/chat.py) |
| First decode and the next turn | A model identity failure latches until restart. The original open descriptor survives path replacement. The opt-in prefix uses the process, configuration, scope and original wire schema. Check expiry before reuse. A different PID is ignored. An incomplete authenticated exchange or a failed send clears the slot. | [Python peer](../../../integrations/local/peer.py) and [local client](../../../src/provider/local.rs) |
| Offering and authorizing an action | Rebuild choices from the current grant, opened files and remaining edits. A cached offer cannot stand in for current rights. Even a visible command requires a fresh valid request. | [Decoder projection](../../../integrations/local/chat.py) and [agent](../../../src/agent.rs) |

The model uses **r** for Read only, **ask** for a read-only question inside Sandboxed, **s** for a writable private draft, **y** for Trusted and **f** for Full access. It tracks five classes of operation. In a recognized Sandboxed chat, opening a file can reveal the guest runner. Editing additionally needs an opened editable file and an edit allowance. An unfamiliar offer, add-ons, Trusted or Full access keep the original grammar at this filter. The controller can reject operations the model can still propose.

## Results and replay

TLC 1.8.0 and tla-ts 0.0.24 agreed on **2,619 generated states, 1,384 distinct states and depth 8**. Both checked [18 invariants](LazyPeer.cfg) and termination under weak fairness. Each rejected 29 deliberate changes and reached 15 witnesses. The [report](LazyPeer.report.json) includes input hashes, the rule violated and the counterexample length including the initial state. Witnesses negate a proposed reachable state, so each must produce a counterexample. Both a cache hit after narrowing permissions and a miss under an unchanged eligible identity are reachable.

Use the [locked formal tools](../../../formal/README.md) and Python 3.11 or later. From the repository root on Linux, set `TLC` to the pinned TLC JAR and run the following commands.

```sh
here=experiments/local/launcher-model
python3 -ISB "$here/verify.py" --tlc-jar "$TLC"
python3 -ISB "$here/test_bridge.py"
```

The [driver](verify.py) runs both engines in fresh directories and compares the full report byte for byte. `--record NEW_PATH` writes a new file for review. A changed graph, unexpected rule, missing witness, unfinished search or checker disagreement fails the run.

The [bridge tests](test_bridge.py) exercise the real Python projection on 240 combinations of schema, guidance, rights, working files and extensions. A [fake CPU binding](../../../scripts/test_peer_prefix.py) and synthetic frames then drive the lazy loader, authenticated exchange and prefix session. The tests check both guidance settings, a renamed file, a sticky failure, changed scope or schema, expiry and failed delivery. They load no model weights and make no network requests. See the [separate terminal trial](../launcher-reads/README.md) for observations with a real CPU model.

## Limits

- Setup can start Python to record the initial model identity. The idle guarantee here starts with a saved profile. A pinned descriptor preserves which file was opened. This assumes trusted runtime files and a stable model after verification.
- The prefix model groups the exact matching fields into identity classes. An eligible prefix may still miss. It does not estimate hits, memory savings, token totals or billing. Restart stands for a fresh process generation. Failed model loading and an interrupted exchange have different recovery paths.
- Shutdown assumes pending OS and runtime work returns. Cleanup checks the original directory and explicitly allows residue after interruption. An interpreter that exits before taking over cleanup may also leave the private endpoint behind. No claim of crash-proof deletion follows.
- The three cuts abstract the OS, scheduling, grant resolution, native decoding and actual writes. The model assumes intact authentication checks and valid operation arguments except where a refusal is modeled. It checks the proposed decisions, with separate tests for the Python bridge. It cannot establish equivalence to every Rust or operating-system path.

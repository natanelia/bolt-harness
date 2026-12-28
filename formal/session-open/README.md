# Opening a saved session without changing the wrong chat

Suppose you ask for `/sessions` and see A above B. Another terminal appends
a task to B. `/session open 1` should still open A. If A itself has a newer
task, `/review` should point to that newer task after opening. The number
identifies the checkpoint. The latest task is checked again.

[SessionOpen.tla](SessionOpen.tla) models this choice, the active chat and
the point at which a new selection takes effect. Its [checks](SessionOpen.cfg)
use a separate table of expected rows, IDs, permissions and outcomes.

## Two ordering changes

Reviewing the session picker at `89dabec` exposed two windows where the
result could disagree with the active chat. [The dispatcher](../../src/chat/checkpoint.rs)
and [checkpoint reader](../../src/store/session.rs) changed at `0a558b0`.

| Interruption | Original ordering | Revised ordering |
| --- | --- | --- |
| The project directory is replaced at the same pathname while checking the latest task. | The earlier identity check can pass and the old checkpoint can become active. | Recheck the directory identity after the task read and decline the open. |
| The policy changes after the last task check. | Only time and cancellation are checked afterward. | Recheck the policy alongside the project. |
| Confirmation fails while opening a session. | The active chat has already changed. | Keep the active chat and its private draft. |
| Confirmation fails while closing a session. | The old chat has detached. | Keep the attachment. |
| Confirmation fails while creating a session. | The new checkpoint has become active. | Keep the previous chat. An empty private checkpoint may remain. It conveys no permission. |

The paired probes toggle only these two ordering decisions. They show
reachable results in a finite model. They do not establish that a real
filesystem race occurred. The Rust test
`a_lost_confirmation_never_switches_the_active_chat` independently
exercises a disconnected receiver for close and new.

## Bounds

- A page contains at most two eligible rows. Other entries represent
  a foreign project, a different policy, a pending effect or a damaged
  checkpoint. An unavailable row can change the numbers on a new page.
  If the refresh fails during loading or delivery, the old numbers are cleared.
  A full ID can still be checked.
- The 110 cases cover inspecting, opening, creating and closing. They
  include reordered and shortened pages, malformed references, new tasks,
  busy or missing records, policy changes and explicit selections.
  The selection classes cover files, tests, pins, globs, a witness and
  a follow-up. A selection can allow inspection and still prevent switching.
- The chat has markers for permission, grant, prefix namespace, cache
  preference, private draft, editor recall and other conversation state.
  Successful changes clear those markers. A failed operation or local
  inspection preserves the state present at the start of that command.
  The model counts the local read of a task journal separately from replaying
  an external action. It allows no model request, command replay or host edit.
- The actions assume stable individual reads and a definite answer from
  the terminal sink. A successful flush only confirms
  the output reached the sink. A change after the final check is
  still possible. A later task must independently check its authority.
  The model abstracts the journal parser, saved project choices and provider caches,
  the effects of separate commands, filesystem durability, concurrent
  writer locking and the receiver. Stored session history does not restore
  a model conversation.

The [paired report](SessionOpen.report.json) records **990 states generated,
880 distinct states and depth 8** on TLC 1.8.0 and tla-ts 0.0.24. Both
checked eleven invariants and termination under weak fairness on the revised
model. Each detected all 39 individual changes at the expected trace depth.
Both reached the five paired outcomes above and ten further witnesses.

See the [terminal navigation test](../../scripts/check_sessions_tty.py) and
[private draft exercise](../../scripts/check_session_switch.py) for runtime
coverage. These use the actual terminal and synthetic sessions.

## Reproduce

Run from the source root. Audit compares the recorded file digests against
a pin for each revision, checks the current model and drivers, and verifies
every reported result. It can run without Git, Java, a JavaScript runtime
or network access. A fresh run reads the exact source files from both local
Git commits using `--no-lazy-fetch`. It requires the
[offline tools](../README.md#run-locally) and `TLC` set to the pinned JAR.

```sh
D=formal/session-open
python3 -ISB "$D/verify_session.py" --audit
python3 -ISB "$D/test_evidence.py"
python3 -ISB "$D/verify_session.py" --tlc-jar "$TLC"
python3 -ISB "$D/verify_session.py" --tlc-jar "$TLC" --replay beforeEmptyFile
python3 -ISB "$D/verify_session.py" --tlc-jar "$TLC" --replay fixedEmptyFile
```

A full run compares the result byte for byte. Add `--record NEW_PATH` for a
separate capture. Each engine runs separately with one worker. The runner
sets a 160 MiB Node old-space limit and a 128 MiB Java heap limit.

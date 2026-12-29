# Sandboxed access across folders

A developer opens `total.py` in the project and `rate.py` in a sibling
folder. NymCode edits one or both files privately. A supported command sees exactly the
current copies in an offline guest. Even if the command succeeds and the
model reports “verified”, the result is **unverified**. Both originals
stay in place. The developer can request an inert diff.

[SandboxedChat.tla](SandboxedChat.tla) checks the [four permissions](../docs/PRD.md#3-one-conversation-and-four-permissions) in three parts.
The [earlier permission model](ChatPermissions.tla) retains its original
three choices and host-command recovery cases.

| Selection | Files | Effect permitted by this selection |
| --- | --- | --- |
| Read only (`r`) | Project | Inspect and answer. |
| Trusted (`y`) | Project | Edit, check and save under the [Trusted save rules](TrustedSave.tla). |
| Sandboxed (`s`) | Eligible named paths across folders | Exact private edits and disposable offline runs on opened copies. |
| Full access (`f`) | Live paths across folders | Host commands with the user's OS and network permissions. |

An answer-only request narrows all four selections. Both cross-folder
selections pause add-ons and require this terminal's fresh grant. The
Sandboxed path also requires history, normal configuration and no managed
policy. The offline boundary applies to the guest. The approved model
route can still receive screened requests, selected code and results.

## Boundary map

| Invariants | Decision and corresponding implementation boundary |
| --- | --- |
| `Human`, `Generation`, `Binding` | [Choose](../src/chat/start.rs) only on fresh user input. [Trust](../src/store/trust.rs) binds the project object, principal, route and policy. Selecting the same letter issues a fresh generation. |
| `Ephemeral`, `Persist` | A second terminal or restart can reuse an eligible project preference. Neither can reuse `s` or `f` through the saved record alone. |
| `Identity`, `Accounting` | For the same ordinary tool set, an intentional switch keeps sign-in, project, prompt prefix, tool schema and the compatible cache identity. No warm-up call. No credit for unreported tokens. |
| `Rotate`, `Prune` | [Chat memory](../src/chat/memory.rs) clears the cache identity on external grant loss. Leave all old handles behind. Drop cross-folder history when changing permissions, including Full access to Sandboxed. |
| `Lookup`, `Narrow`, `Authority` | The [dynamic model view](../src/agent.rs) and `Agent::sandbox_action` must respect the four selections. The [shared schema](../src/provider.rs) grants no rights. |
| `Recheck`, `Withheld` | Reopen authority at both reads, both model projections, edit, guest preparation, launch, collection, finish and export. A denial withholds the corresponding operation or payload. |
| `Targeted`, `Screened` | [Source access](../src/source/across.rs) rejects ineligible paths. Screen each outgoing request independently, including guest results and prior context. |
| `Exact`, `Private` | `Private::change` in `src/sandbox.rs` uses [workspace edits](../src/edit.rs) to require current spans, revision and unique old bytes. Keep all edits private. Never install a Sandboxed candidate. |
| `Atomic`, `Archived` | A stale second file rejects the entire batch. Switching into Trusted or Full access after a private edit leaves both host files unchanged and retires the overlay. |
| `Offline`, `Copies`, `Disposable` | [Guest staging](../src/sandbox/runner.rs) uses the complete set of selected copies at their current private revision. [Guest execution](../src/guest.rs) cannot transfer scratch writes back to the overlay or host. |
| `LostReply`, `Drained` | Unknown guest settlement remains pending. A completed response requires a fresh follow-up projection and settled work. |
| `Unverified`, `Deliberate`, `Complete` | A successful read-only path can answer. Completed edits or execution stay unverified. [Export confirmation](../src/chat/export.rs) requires a deliberate user request with a matching diff and destination. [Writing the inert package](../src/store/publication.rs) never grants installation. |

## Bounds

The [paired report](SandboxedChat.report.json) covers 2,634 generated states,
1,376 distinct states and depth 13 per engine. TLC 1.8.0 and tla-ts 0.0.24 each
check [28 invariants](SandboxedChat.cfg) and termination under weak fairness.
Each of 119 deliberate mutations must break a named rule at a specific
shortest trace length. The 39 reachability checks negate desired states one
at a time. Each gate has a bypass mutation and a reachable denial after
another terminal renews the same permission.

- **Choice** starts with one prior permission or none. It models a local
  choice, reuse, loss of binding or a refused prompt. A retained external
  turn represents any prior cross-folder content. Even an explicit switch
  to the same permission issues a new generation and prunes that turn.
  Counters represent prior usage. Pausing optional add-ons can change
  the transmitted tool schema. Keeping the cache identity does not
  guarantee provider retention or a hit.
- **Matrix** tests 14 proposed operations for each permission with and
  without an answer-only restriction. A permitted operation still needs
  its ordinary policy, resource and evidence checks. `addon` means an
  already approved project selection.
- **Task** begins with a current `s` ticket. It reads two files, projects
  context, edits zero, one or both files, optionally runs one command,
  projects again and finishes. After a successful edit the developer may
  request an export and select a new permission. Each command changes
  scratch so accidental import is observable.
  Successful exit, failed exit and missing settlement are distinct.
- **Faults** cover one race at a time, including renewal between guest
  preparation and launch, a changed loaded input or one invalid argument.
  A refusal ends that path. A denied export can leave an earlier private
  result intact. The export decision covers one active Sandboxed grant,
  a particular diff and its destination. Restart recovery and disk format
  are outside this model.

The model assumes trustworthy identity and byte comparisons, atomic
observations at each guard, sound screening and an enforced offline guest.
It cannot prove the Rust implementation, filesystem semantics, guest
isolation, arbitrary command behavior or inference quality. The separate
`scripts/check_sandbox.py` terminal test exercises the sibling-folder
example against a built executable.

## Reproduce

Use the [pinned engines](README.md#run-locally) and a fresh output path.
The [driver](check_sandboxed_chat.py) checks exact graph counts, source
hashes, named failures and trace lengths including the initial state.
Single-case replay checks both engines and cannot publish a full report.

```sh
python3 -ISB formal/check_sandboxed_chat.py --audit
python3 -ISB formal/test_sandboxed_chat.py
python3 -ISB formal/check_sandboxed_chat.py --tlc-jar "$TLC" --replay skip_launch
python3 -ISB formal/check_sandboxed_chat.py --tlc-jar "$TLC" --replay RenewAt_launch
python3 -ISB formal/check_sandboxed_chat.py --tlc-jar "$TLC" --jobs 1 --out /tmp/SandboxedChat.new.json
python3 -ISB formal/check_sandboxed_chat.py --audit /tmp/SandboxedChat.new.json
```

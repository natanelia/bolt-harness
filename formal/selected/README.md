# Exact references on an active Sandboxed draft

This experiment checks the first selection in NymCode alpha.11 at `465020359aa7704d47baab37ea74a0ff70cc36f4`. It extends [SandboxDraft](../SandboxDraft.md) and [SandboxedChat](../SandboxedChat.md). The controller and release inputs are unchanged by this experiment.

**The terminal withheld all prompt bytes in seven interrupted handshakes.** The baseline model also shows why saving a request record can leave time for a concurrent edit. Revision `4f7eaf1` compares all originals once more after that record is saved. The terminal and formal results below distinguish these two versions. Here, `shipped` names the baseline in the model. Both builds are development snapshots.

## What ran

The [terminal fixture](runtime.py) uses the frozen Linux x86-64 executable with SHA-256 `d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9`. Two real pseudo-terminals share an isolated synthetic project and a [scripted peer](../../scripts/check_sandbox.py). The observer counts incoming bytes at the peer. It can pause after the 32-byte client nonce and before the server's proof. The ordinary [local protocol](../../integrations/local/peer.py) still authenticates each request. No remote endpoint, model inference, guest execution or publication is involved.

The [capture](runtime.report.json) contains **26 receipts and 20 scripted decisions**. The fixture creates an active proposal changing sibling A from 40 to 73 and sibling C from 1 to 33. The next request names A and a project file B. The first line of each is exactly 6 KiB. C must be restored and checked even though its contents must stay out of that selection.

| Test | Observed outcome |
| --- | --- |
| Missing second file | Restore, first inspect complete, second inspect blocked. No context build or peer connection. |
| Malformed second selector | Restore completed. Neither new file was inspected. |
| Clipped range or more than 12 KiB | Both inspections completed. The controller withheld the entire group. |
| Repeated literal and alias | An identical token was removed before inspection. A second spelling still cost a read and charged bytes. Equal handles collapsed to one view. Two 7 KiB aliases exceeded the allowance. |
| Ordinary question and `/ask` | One ordered observation contained the private A and current B. The `/ask` views had no edit rights. C stayed unopened. |
| Changed C before restoration | No task or connection. NymCode requested a deliberate return to disk. |
| During authorization | Edits to A, B or C preserved length, inode and modification time. Each edit, `/stop`, revocation, and a second terminal narrowing or renewing the grant sent only the nonce. Each produced zero decisions. |
| After authenticated request delivery | The peer changed C before returning its answer. NymCode withheld the obsolete answer. The fixture checked the concurrent save before restoring its synthetic source. |
| Between tasks | Local permission changes and same-letter renewal discarded the live turn, handles and active draft while retaining the compatible routing scope. Three external grant changes caused three fresh scopes on reauthorization. One static prefix and tool schema persisted across all four scopes. |

The fixture checks the actual ordered timing operations, receipt exits, draft identifiers, observed frame counts, span contents, host file identities and bytes. It stores no frames, grants, credentials or raw cache scopes in the report. Its cache counters are simulated. Stable identity cannot establish a provider cache hit.

## Model and limits

[Selected.tla](Selected.tla) starts with a valid, completed private draft. Two selected ranges, three files and at most one interleaved event bound the main trace. One successful turn can cross one more permission or memory boundary. Numbers denote byte identities. The model uses 10, 20 and 30 for the host versions and 11 and 31 for the private edits. A changed B before its first read can be captured as the new version. A changed origin of an existing draft invalidates that draft.

| Boundary | Checked behavior |
| --- | --- |
| [Parser](../../src/chat/mentions.rs) and [opening](../../src/agent/sandbox.rs) | Parse before new reads. Check the ticket on each inspection. Reject missing, short or excessive selections. Preserve order and charge alias bytes before removing repeated handles. |
| [Private copies](../../src/sandbox.rs) and [projection](../../crates/nymcode-core/src/projection.rs) | Restore edited bytes. Reopen all loaded origins, including C. Project one complete current observation with the requested authority. An unrepresentable group cannot be split. |
| [Request and intent](../../src/agent.rs) | Separate context, authorization, full freshness guard, intent append, final authority check, frame transfer and answer acceptance. A counted local attempt after append need not have exposed data. |
| [Trust](../../src/store/trust.rs) and [memory](../../src/chat/memory.rs) | A same-letter regrant still changes the ticket. Discard capability and live context separately from eligible static prefix identity. External grant loss rotates the cache scope. |

TLC 1.8.0 and tla-ts 0.0.24 agreed on all three exhaustive checks, termination under weak fairness, the named invariant violated in each mutation and the shortest witness lengths including the initial state. The [formal report](Selected.report.json) records input hashes and both engines' results.

| Variant | Generated | Distinct | Depth | Invariants | Mutation checks | Reachable witnesses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `shipped` | 425 | 325 | 16 | 19 | 37 | 23 |
| `post_journal` | 419 | 319 | 16 | 20 | 1 | 7 |
| `moved_guard` | 433 | 333 | 16 | 21 | 6 | 10 |

**Journal witness.** In `shipped`, `Agent::intent` checks the three origin seals before appending the durable request intent. The subsequent timed local operation checks the grant, cancellation and endpoint. It does not reopen all copies after that append. In the 14-state `DuringJournal` trace the origin of A changes from 10 to 15 during this interval. The peer receives the group 11 and 20. The later freshness guard prevents answer acceptance. The final host state differs from the one validated for disclosure.

**Check placement.** The named `post_journal` variant adds a full rescan after the append at dispatch. It blocks changes to A, B and C in this window. Removing the rescan violates `PostGuard`. The `moved_guard` variant relocates the earlier request scan to the same dispatch point. It retains the pre-projection grant check and full pre-intent scan. The `EarlierA`, `EarlierB` and `EarlierC` witnesses show the tradeoff. A change just before projection can allow local prompt construction and a nonce, then the intent guard blocks the request body. Both variants keep the final disclosure check. Revision `4f7eaf1` uses `moved_guard` for the local route. It retains the original early comparison plus a final check on the ChatGPT route. The model and PTY exercise the local path only.

**Implementation check.** The [second capture](moved.json) used the Linux x86-64 debug build with `checkpoint` from `4f7eaf1`. All 26 receipts matched the baseline observations field for field except for executable identity. Both engines found the same 16 projected traces and rejected the three altered controls on the new variant. A separate [test-only synchronization point](../../scripts/check_sandbox_sync.py) paused after saving the request intent. Changing the contents of an original while preserving its length and modification time withheld the prompt. Keeping that file unchanged delivered it once. A normal build contains no pause point.

**Remaining interval.** All three variants admit the 14-state `DuringSend` witness, where A changes after the final guard while the frame is in flight. A source recheck cannot freeze a mutable host. The synchronized test covers the end of the journal step. It does not change a file while a frame is in flight.

The [conformance check](conform.py) converts all 16 captured tasks with an active draft into reachability predicates over the shipped model. It preserves inspect order, phase of interruption, projection, decision and answer status. [Both engines](conformance.json) must find each trace and exhaust the graph without finding three altered traces that reorder operations, accept a stale answer or send after cancellation. The other ten tasks establish drafts or test later permissions in the PTY. These projections demonstrate compatibility with the bounded model. The tests do not prove Rust refinement or every possible interleaving.

The model abstracts parsing into representative outcomes, includes no arbitrary filesystem aliasing, assumes sound identity checks and treats each guard as an atomic observation. It considers complete frames. It omits transport fragmentation, revocation in the middle of a frame, process crashes and simultaneous faults. See the [existing parser and terminal regressions](../../scripts/check_sandbox_refs.py) for broader syntax cases.

## Replay

Use Python 3.11 or newer, the [pinned local formal tools](../README.md#run-locally) and the named Git revision. Set `TLC` to the pinned JAR and `NYMCODE` to the captured executable. The PTY test requires Linux and permission to bind temporary Unix sockets. Run from the repository root. All checks here ran on CPU 4, one checker at a time. The driver bounds the Java heap to 128 MiB and the Node old generation to 160 MiB.

```sh
here=formal/selected
taskset -c 4 python3 -ISB "$here/test_evidence.py"
taskset -c 4 python3 -ISB "$here/verify.py" --tlc-jar "$TLC"
taskset -c 4 python3 -ISB "$here/runtime.py" "$NYMCODE"
taskset -c 4 python3 -ISB "$here/conform.py" --tlc-jar "$TLC"
taskset -c 4 python3 -ISB "$here/moved.py"
# In the same tree, set BH_MOVED to a build of 4f7eaf1.
taskset -c 4 python3 -ISB "$here/moved.py" --tlc-jar "$TLC" --binary "$BH_MOVED"
cargo test --offline --locked --features checkpoint --bin nymcode agent::sandbox::recheck_after_intent -- --ignored --exact --nocapture
```

The first command checks the archived evidence without the engines or the executable. For a single counterexample or witness, pass `--replay DuringJournal`, `--replay BlockedA` or `--replay DuringSend` to `verify.py`. Full runs compare with the committed records. Use `--record NEW_PATH` for an independent capture.

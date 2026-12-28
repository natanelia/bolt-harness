# Repeated Sandboxed folder searches at 54f45bc

[Folder.tla](Folder.tla) checks when a full search can skip a second walk
under the rules of commit 54f45bcea581f5a7ba893ddf0a3386c663619e45. A local
command consumes the previous comparison. A model task pins every previously
searched path, even when a search returned zero hits. Both read eligible
originals again. Only a model search applies private edits to its matches.

## A live search can miss a moving match

The `MixedReads` witness starts after an earlier successful search for 43 in
files containing 41 and 7. The following sequence occurs during the repeat.

| Event | First file | Second file | Value just read |
| --- | --- | --- | --- |
| Start the repeat | 41 | 43 | |
| Read the first file | 41 | 43 | 41 |
| Another process updates the first file | 43 | 43 | |
| It updates the second file | 43 | 7 | |
| Read the second file | 43 | 7 | 7 |

Each individual read is stable. The new walk observes `(41, 7)`, which
matches the previous proof, so the terminal can report zero hits. **At every
instant of the repeat at least one file contained 43.** If the disk stays at
`(43, 7)`, another walk would detect the difference. In this particular
schedule the `always_check` control does so at state 9. A subsequent private
guard would also reject the changed originals. Even two matching live walks
provide no general guarantee of an atomic filesystem snapshot.

## Model and implementation

The first search for 43 has no hits. The model then chooses one continuation.
Searching a second folder adds a third search back in the first folder.
There are 27 local and 26 model terminal paths, including one injected call
at the helper boundary. One token stands for the complete current Sandboxed
approval. A new approval has a different token. Missing permission or an
external replacement blocks entry. Events can also invalidate permission
during a walk, before verification or before a later check.

| Model | Code in the pinned revision |
| --- | --- |
| `Start`, `Again` | [Session::parse, lookup_access, local_folder and run](../../src/chat.rs) consume the last proof on a malformed search, clear it for other commands and store a new one only after successful local display. [Access](../../src/store/trust.rs) binds the saved approval. `renew` clears the old proof. `foreign` deliberately supplies it directly to the helper with a fresh token to test the independent grant binding. |
| `TailRead`, `Check` | [folder_file, visit, find and Proof::check](../../src/source/scan/folder.rs) read and compare originals. [Scan::mark and directory](../../src/source/scan.rs) include directory and file metadata. [checked_read](../../src/source.rs) checks each opened file. The real [folder binding](../../src/source/across.rs) validates the selected root. |
| `Offer`, `Guard` | [Private::search and guard](../../src/sandbox.rs) refuse a changed prior proof and revisit all pinned paths. `ok` records a search result returned to the caller. `guarded` records a separate later [controller check](../../src/agent.rs). A model tool result alone establishes no provider delivery or successful final answer. |
| `Visits`, `Retention`, `Answers` | The [open-count fixture](../../scripts/check_sandbox_walks.py) exercises the local lifecycle. The [folder fixture](../../scripts/check_sandbox_folders.py) exercises private edits, omitted entries, changed nonmatches and new files. These links identify corresponding runtime checks. This driver runs only the formal checks. |

The model tracks three eligible file slots and two resolved paths. Nonzero
file values encode complete content identities with one literal each. Zero
means absent. Slot 1 may hold a private edit of inode 10 to 43. Local searches
ignore a parked draft. A new private workspace can restore an edit without
restoring search proofs. A same-size change from 7 to 8 alters the proof even
though neither value matches. The root identity, one file identity and the
omitted count vary separately. Omitted file contents never enter the identity.
`walks` counts visits started by one find, excluding later controller guards.

The assumptions are stable individual file reads, deterministic ordering,
validated paths, independent fresh grant tokens and collision-free identity
comparison. A distinguished unsafe value models a rejected late file. The
first walk can interleave file reads and writes in the shown schedule. A
verification walk and a later guard each observe a stable disk in this model.
The cases sample changes at selected boundaries. They omit other races,
mapping limits, parsing, multi-term matching, byte offsets, truncation, draft
restoration mechanics, timeouts, provider calls and actual OS behavior. Checks
apply to this finite model of the named revision. No Rust refinement proof
is implied.

## Offline evidence

[The paired report](Folder.report.json) records 307 generated states, 254
distinct states and depth 17 on each engine. The configuration checks eight
invariants and termination under weak fairness. Both engines must catch all
32 single changes at their named invariants and reach all 13 witnesses by
refuting their negations. Trace lengths include the initial state. The audit
checks those lengths, the engine versions and hashes of local formal inputs
and historical Rust and fixture files. Source links above follow the checkout.
The report always binds the specified commit.

Run from the repository root with that commit available locally. Audit needs
Python and Git. For fresh runs use the [pinned offline tools](../README.md#run-locally)
with `TLC` set to the local TLC 1.8.0 JAR. The driver invokes tla-ts 0.0.24
and TLC sequentially with one worker, 160 MiB of Node old space and a 128 MiB
Java heap. The complete run compares its output to the saved report. Add
`--record NEW_PATH` to write a separate capture.

```sh
taskset -c 4 python3 -ISB formal/folder/check_folder.py --audit
taskset -c 4 python3 -ISB formal/folder/test_evidence.py
taskset -c 4 python3 -ISB formal/folder/check_folder.py --tlc-jar "$TLC"
taskset -c 4 python3 -ISB formal/folder/check_folder.py --tlc-jar "$TLC" --replay MixedReads
```

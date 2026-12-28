# Can a follow-up edit the right private file and leave both projects intact?

On Linux x86-64, the two development builds agreed on all [file selection outcomes](selection.json). A marked sibling file was available before the first decision. Bolt kept the changed version for a follow-up and blocked an outdated draft. The same-named file in the starting project stayed intact. Thirteen invalid or unavailable selections were refused. The [second run](selected-after.json) repeated this after the final source check moved closer to sending.

Both runs drove real terminals with a scripted local peer and synthetic source. No prompt went to a live account. They check what the controller delivers and enforces. The [local model study](../../../experiments/local/marked/README.md) separately tests what a model chooses to do with the evidence.

| Binary | Exercise | Observations |
| --- | --- | --- |
| `4650203` release profile, Linux musl | [Sandboxed with offline guest](guest.json) | 42 tasks, 113 scripted decisions. 16 answered, 11 blocked, 15 partial. Two-file export matched the preview and refused an outdated copy. |
| Same | [Project chat](project.json) | A read used no guest. A repair used two guest runs for the specified check. |
| Same | [Direct project saves](saves.json) | Four cases, each with 15 interruption checks. Three remained partial and one had a verified contract. The driver reported matched seals and refused changed file identities. This report has no embedded build ID. |
| `4f7eaf1` debug, Linux GNU | [Sandboxed without guest](guard.json) | 38 tasks and 94 scripted decisions. The same export checks passed. |
| Same | [Permissions](permissions.json) | Every ordered pair of the four permissions, including same-choice renewal. 55 requests retained one stable envelope. Earlier spans expired and late answers were blocked. No cache usage was reported. |

In the four cross-folder guest tasks the script exits were `0`, `0`, `7` and `0, 0`. The controlled failure exercised TypeScript. **All four tasks stayed partial** because these were model-requested scripts without independent acceptance contracts. The scripts ran against copies in a disposable Linux guest. The selected source files on the host were unchanged.

The [TLA+ model and trace replays](../../../formal/selected/README.md) cover 26 additional receipts for each controller. The second controller repeats a final source comparison after saving intent. A separate synchronized check changed a file there and observed no prompt delivery. Other programs may still modify host files while data is in transit.

## Reproduce

Use a trusted Linux x86-64 test host with [the guest and checker](../../../docs/RUNNER.md) and the matching executable from each Git revision. Set `BH_BEFORE` and `BH_AFTER` to their paths. Use release binaries for timing. The debug capture serves as a functional check only.

```sh
python3 -ISB evidence/development/sandbox11/audit.py
python3 -ISB scripts/check_sandbox_refs.py "$BH_BEFORE"
python3 -EsB scripts/check_sandbox.py "$BH_BEFORE" --guest
python3 -EsB scripts/check_chat_goal.py "$BH_BEFORE" --guest
python3 -EsB scripts/check_saved.py "$BH_BEFORE" --guest
python3 -ISB scripts/check_sandbox_refs.py "$BH_AFTER"
python3 -ISB scripts/check_sandbox.py "$BH_AFTER"
python3 -EsB formal/check_permissions_runtime.py "$BH_AFTER"
```

The [audit](audit.py) checks event counts, outcomes, binary pins and available driver hashes from Git. This provides a consistency check for the recordings. The [terminal fixture](../../../scripts/check_sandbox_refs.py) exercises behavior directly.

The [sibling layout exercise](layout/README.md) uses a later controller. Three more programs imported code from neighboring folders in their original spelling. Five invalid commands stopped without a launch.

## Can a private search remove the next read?

Five exact lines saved one model request each. The same nine tasks took [28 decisions before](citation-reference.json) and [23 with automatic citations](citation.json). A scripted local peer requested a precise line only when the search had no citation. It checked the file, line number, byte range, revision, permission and text before using the result.

| Shared cases | Earlier | Automatic |
| --- | ---: | ---: |
| Project hit, sibling hit and an exact 1 KiB line | 9 | 6 |
| Repeated, overlapping, over 1 KiB and absent | 12 | 12 |
| Private edit followed by a question about the draft | 7 | 5 |

The updated build also handled two extra tasks with nine decisions. One used two files named `rate.py`. After changing the sibling, the fixture attempted to reuse the project file's old citation. Bolt rejected it despite unchanged bytes, issued a fresh one on request and kept both edits private. During the other task an editor saved a new value of the same length and restored the previous modification time. The old answer was withheld.

The [driver](../../../scripts/check_sandbox_search.py) used Linux x86-64 on both sides. The earlier build is release musl at `452db91`. The candidate is debug GNU at `ccc0ed5`. Compare only action counts, outcomes and references. The study has no evidence about provider charges, speed, token savings or how often a model would choose this action. No model inference ran.

```sh
python3 -ISB scripts/check_sandbox_search.py "$BEFORE" --control
python3 -ISB scripts/check_sandbox_search.py "$AFTER"
```

## A search is separate from opening a file

[Linux terminal recording](folders.json) · [Driver](../../../scripts/check_sandbox_folders.py) · Build `070944f` using `cargo build --offline --locked --features checkpoint --bin bh` with debug symbols and incremental compilation off.

Eighteen local commands used zero model requests. They exercised quoted and absolute folders, several search terms, hidden entries, an oversized file, source screening, conflicting path names, invalid selections and a permission downgrade. A folder with 23 occurrences showed only the first eight and kept an independent last-line match for another term.

Six chats used 20 scripted decisions. Two answers cited the exact file and line. An intervening private edit changed the search results in the draft and left the local preview intact. A script named by search alone could not run. Adding a source file or making a same-length change in a file with no previous hits invalidated a pending answer, including when the original modification time was restored. All host changes in those two scenarios came from the test fixture. No guest, external model, host command or verified verdict was involved.

```sh
python3 -ISB scripts/check_sandbox_folders.py target/debug/bh
```

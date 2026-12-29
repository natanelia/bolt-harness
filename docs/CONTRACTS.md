# What a result means

A NymCode check is tied to selected working bytes, an exact candidate, the checker build and a fixed expectation. The agent can propose edits and explain uncertainty. Only the controller assigns a result.

## Choose the check

### An existing failing test

Use `--test relative/path` with an existing `unittest` or `node:test` file under `--base`. Include its project dependencies using `--read`, `--context`, `--file` or `--scope`. The designated test is automatically added as read-only. No project package manager runs. Imports use only selected sources and the standard libraries in the [guest profile](RUNNER.md).

```sh
nymcode fix "Escape slashes inside URL segments" --base examples/web \
  --scope src --test tests/routes.test.mjs

nymcode check --base examples/catalog --scope src --test src/search.test.ts \
  --patch evidence/mcp-session/catalog-patch/change.patch
```

Add up to three `--regression PATH` arguments for protected behavior in other files. NymCode freezes the contents, order and adapters, and by default runs one isolated guest per file and revision. Only the primary `--test` may fail initially. All files must report at least one test. The group must contain 2–64 tests in total. Names in a group include their one-based member number. The complete group shares a 48 KiB evidence allowance. The controller rejects duplicate paths or missing observations and never drops a file to fit.

```sh
nymcode fix "Preserve lane connections" --file lanes.py \
  --test tests/test_removal.py --regression tests/test_snapshot.py
```

With `--fail-fast` and one or more regressions, a confirmed assertion can end a candidate check after its first failing **file**. Put the most useful witness first. In chat, use `/fail-fast on` or `/fail-fast off` for the original file order. The switch applies to `/fix` and stays set until changed or the terminal closes. Read-only questions never launch test guests. All tests in each observed file must match the frozen order and inventory. The baseline and any accepted patch still require the full group. NymCode reserves enough starts for the entire group before launching it. A missing or partial result never authorizes this shortcut.

`nymcode explain` lists the omitted tests under `not_run` and marks their files unavailable. This is separate from skips reported by the test framework. A later edit starts the group again. Rechecking a retained patch must reproduce the earlier observations. A previous full result still requires those rows, even with `--fail-fast`. A new full run may add observations to a recorded early failure only if it reproduces the complete recorded prefix.

For a repair that repeatedly breaks one regression, opt into `nymcode fix --retry-first`, `nymcode run --retry-first` or `/fail-fast retry`. This includes fail-fast. When the first confirmed failure is in a regression, the next edit tries that file first, then the rest in their declared order. The hint lasts one edit and stays inside the task. Another failure can supply a new hint. If a different file fails next, the extra launch can cost time. Leave this off for a fixed order. [Paired Python and JavaScript runs](../evidence/development/retry-first.md) include the cases where it saved two launches and where it added one.

The JSON receipt’s `first_tests` maps reordered revision IDs to one-based file numbers. File 1 is the primary test. A `required` event keeps that original `member` number and adds `position` when the order changes. Recovery reports the hint as `retry_test` on the check that produced it. `nymcode revisions` lists `tested_files` in execution order for each recorded group. For example, `[3, 1]` with `stopped_after` equal to 2 means file 1 failed second and file 2 did not run. A full result returns to the declared order before grading. The checker compares a shortened result against the matching files in execution order. No earlier pass substitutes for evidence on a new edit.

The baseline must expose 2–64 distinct tests, one assertion failure located in the selected test file and at least one pass. The candidate must produce the same ordered inventory, all passing. No new skips, startup failures, timeouts, missing results or renaming tests can satisfy the check. The baseline grade counts matches with the required **before** behavior, including the failing assertion. The diagnostic shows the assertion itself.

- Python uses `unittest.TestLoader` on one module. Custom `load_tests`, subtests, expected failures, setup errors and skips are unsupported.
- Node uses flat `node:test` tests with standard assertion failures. Nested suites, skips, todo cases and unrecognized error shapes are unsupported. TypeScript uses Node's type stripping. No type checking, transpiler plugins or dependency downloads.
- These are **in-process observations**. Project code can influence the runtime and test reporter. Preserving inventory and test bytes improves evidence but cannot prove absence of test interference. No other test files are implicitly executed.

### Typed function examples

Use `--contract FILE` for an explicit JSON file supplied or reviewed by the developer. The contract path is interpreted from the invoking directory. Paths inside it use the project root. Keep it separate from selected source inputs. For example, this subset of the [checkout contract](../examples/checkout/acceptance.json) exercises an oversized voucher and one ordinary order.

```json
{
  "kind": "function",
  "entry": "shop/pricing.py",
  "function": "invoice_total",
  "cases": [
    {
      "name": "voucher does not pay shipping",
      "args": [[{"quantity": 2, "unit_cents": 1200}], 3000],
      "before": 0,
      "after": 550
    },
    {
      "name": "ordinary voucher",
      "args": [[{"quantity": 1, "unit_cents": 900}], 100],
      "before": 1350,
      "after": 1350
    }
  ]
}
```

The default purpose is `repair`. Use `"purpose":"feature"` for an intended behavior addition. Both require at least two named examples with distinct argument lists, one intended change and one preserved result. The combined limit is 32 function examples and structural checks. Up to 16 positional parameters per case. Use JSON values and a reserved `{"$throws":"ValueError"}` shape for an expected exception type. Keep each value within 2 KiB and the complete contract within 32 KiB. Use unique case names made of letters, digits, spaces, periods, underscores or hyphens.

The selected entry module must provide the named function. The guest returns typed observations and the arguments after each call. The Rust controller compares both with the frozen contract. Non-matching inputs, changed arguments, missing results, malformed frames or different revision IDs fail the comparison or make the evidence incomplete. Calls within a revision share a guest process. A new revision boots a fresh guest.

Function expectations remain on the host during guest execution. A reported example can appear in the attached client's evidence. These development cases are visible. Keep independent hidden grading outside the session.

### Refactor with preserved examples

Set `"purpose":"equivalence"` to require the same typed results on both revisions. Include at least two distinct inputs and at least one observable change to a literal count in an editable file. For example, this contract checks the replacement of an addition with a multiplication for three integer inputs.

```json
{
  "kind": "function",
  "purpose": "equivalence",
  "entry": "cost.py",
  "function": "double",
  "cases": [
    {"name":"zero", "args":[0], "before":0, "after":0},
    {"name":"negative", "args":[-1], "before":-2, "after":-2},
    {"name":"positive", "args":[3], "before":6, "after":6}
  ],
  "structure": [
    {"name":"old expression", "path":"cost.py", "literal":"x + x", "before":1, "after":0},
    {"name":"new expression", "path":"cost.py", "literal":"x * 2", "before":0, "after":1}
  ]
}
```

The guest receives only the function name, module and arguments. NymCode rejects extra rows, grades argument preservation, counts the approved source literals on the host and recomputes those counts at review. `nymcode explain` separates function observations from host counts for each revision. Names must be unique across both lists. Repairs and features can also add `structure` checks. Those counts cannot replace their required changed and preserved function examples.

NymCode measures the structure of the sealed revision before starting a function guest. A mismatch on the original working files makes the baseline incomplete. No edit, model decision or guest is needed to discover that mismatch. A private revision that contradicts a required source condition fails. The receipt names every omitted function in `not_run`. The corresponding obligations are unavailable and carry no evidence. This is distinct from a skip reported by a test runner. A later corrected revision must still pass every source and behavior check.

The [paired guest runs](../evidence/development/early-rejection.md) cover both Python and TypeScript. A retained candidate can already have complete behavior observations. NymCode repeats those calls even when an added structural requirement would reject that revision. A previous source-only rejection may short-circuit again only when the fresh observations for the original cases match its entire recorded digest.

The claim is limited to the supplied inputs and literal counts. Counts include comments and strings. They cannot establish the meaning of an expression or prove equivalence for other inputs. Run `python3 scripts/check_equivalence.py /path/to/nymcode` with the matching Linux guest to exercise both checks, counterexamples, review and export.

### Exact text checks on any platform

Text contracts count non-overlapping, case-sensitive literal matches in selected UTF-8 files. They can verify a requested spelling change and a neighboring constant. They give no assurance about runtime behavior, syntax or the meaning of a match inside a comment.

```json
{
  "kind": "text",
  "cases": [
    {"name":"old", "path":"src/view.ts", "literal":"Grey", "before":1, "after":0},
    {"name":"new", "path":"src/view.ts", "literal":"Gray", "before":0, "after":1},
    {"name":"preserve", "path":"src/view.ts", "literal":"saved = 42", "before":1, "after":1}
  ]
}
```

The same size and changed/preserved case rules apply. Each path and literal pair must be unique. Literals are 1–256 bytes. A positive result certifies exactly the stated counts.

### Answer one missing expectation

If a contract omits one `after` value, review that example first. The developer decides what should happen. The question shows the input and the supplied `before` value. The baseline still has to demonstrate that value. Previewing the question reads only the explicit contract, uses no model and starts no project code.

Try the [standalone example](../examples/witness/cases.json) from the repository root. It asks how many `Gray` literals the corrected file should contain. The previous label must disappear and the adjacent constant must survive.

```sh
nymcode witness --contract examples/witness/cases.json
nymcode check --base examples/witness --file src/view.ts \
  --contract examples/witness/cases.json \
  --expect '3a86e6316faaa7d02ba7630c8ad55499de28cfa2a7bad8ea7dcc797467fe169f=1' \
  --patch examples/witness/label.patch
```

Use the full ID printed by the first command. This example ID identifies the exact bundled bytes, including line endings. If it differs, review your local contract again. Changing `=1` to `=2` asks for two matches and the patch fails. An answer is ordinary JSON, including the quotes around a string. `null` is an explicit JSON value on function contracts. Literal counts and file presence require integers. Command arguments may appear in process listings and shell history. Keep sensitive material out of them.

In chat, first select the same source and contract from the appropriate working directory. For the example, start `nymcode chat --base examples/witness` from the repository root.

```text
/file src/view.ts
/contract examples/witness/cases.json
/witness
/expect 1
/checks
/fix Change the label from Grey to Gray and keep the saved value
```

The last command uses the selected model route. The question and answer commands are local. The next task consumes the answer even if it fails. A read-only question discards it. Use `/expect clear` to start over. `/forget`, `/checks clear`, `/clear` and a branch change also discard pending answers. These commands leave existing receipts intact.

- Supply exactly one missing value in `cases` of a function or text contract. An existing value, including `null`, is fixed. Complete multiple missing values or additional structure rules in the reviewed contract itself.
- The same `--expect 'ID=JSON'` works with `check`, `fix` and `run`. The ID binds the original file. The frozen contract ID also covers the answer, plan and checker. A changed file blocks a stale answer or review. The original file is never rewritten.
- All ordinary checks and grants apply. The answer has a 2 KiB limit and the completed contract retains its 32 KiB limit. Filling a gap cannot bypass a missing neighbor or permit a test change.
- The plan and receipt label `answered_case` using a one-based index. `nymcode explain` attributes that candidate obligation to `operator witness`. The completed plan is retained under the task's privacy policy. Guest requests still contain inputs only. Normal model exposure includes relevant check observations.

### File presence

Use `"measure":"presence"` instead of a literal for a path whose existence matters. Supply numeric `0` for absent or `1` for present. A zero-byte existing file is present. An unused `--create` slot is absent. NymCode checks the selected revision's manifest and bytes, including during independent replay. Missing inputs in a damaged record cannot supply evidence of absence.

```json
{
  "kind": "text",
  "cases": [
    {"name":"new path", "path":"src/added.ts", "measure":"presence", "before":0, "after":1},
    {"name":"definition", "path":"src/added.ts", "literal":"const total = 3", "before":0, "after":1},
    {"name":"existing empty file", "path":"src/empty.ts", "measure":"presence", "before":1, "after":1}
  ]
}
```

This example needs `--create src/added.ts --read src/empty.ts`. A preserved presence check by itself says nothing about a file's contents. Use a read-only grant for exact preservation. The same presence selector can appear in the `structure` array of a function contract, where the controller compares it independently of the guest.

## Source and edits

Use forward slashes and project-relative paths. Paths support ASCII letters, numbers, periods, hyphens, underscores and internal spaces. Select at most 16 disjoint directories. The walk stops at 128 directories, 2,048 entries, 64 approved files, 128 KiB per file or 384 KiB total. It skips hidden names, dependency directories and non-code entries. Literal search covers only selected inputs and reports truncation. Exact file selection additionally allows plain text, Markdown, TOML, YAML and JSON. See [path validation](../src/source.rs) and [directory selection](../src/source/selection.rs).

File reads reject links, special files, case collisions, hard-linked inputs and nested repositories below a selected root. NymCode seals a manifest, reopens selected inputs and checks for changes at action and delivery boundaries. This is a consistency check under a stable working view. It does not provide a filesystem-wide point-in-time snapshot or protection from a malicious local administrator.

An inspect handle identifies the task's current revision, path, byte range and content. A private edit can contain up to 16 non-overlapping exact replacements. Each old substring must occur once in its referenced span. A conflict produces no write. Installing a revision expires old handles. No implicit formatting occurs. Diffs are canonicalized, reapplied locally and compared with the candidate. A reviewed external patch must use exact unified hunks and `a/` and `b/` paths. New files require `--create` and `--- /dev/null`. Non-text patches, renames, permission changes, extra paths and offsets requiring fuzzy matching are unsupported. The patch size limit is 160 KiB.

### Private file removal

Choose `--delete src/retired.ts` or `/delete src/retired.ts` for a file that should disappear. This grants only reading and private removal of this file. An ordinary `--file` or `--scope` edit that empties a file leaves it present. A directory grant never implies removal. A managed policy must allow both `edit` and `delete`.

The path must name an existing, nonempty, owner-writable, non-executable source file. Keep tests, control files and read-only trees protected. A writable scope can include the path, but a second explicit file grant for it conflicts. NymCode binds the spelling and identity of its parent directory, checks for aliases and limits the parent scan to 2,048 entries.

A function contract can combine a behavioral example with this structural requirement. A text contract can use the same case in `cases`.

```json
{"name":"retire old copy","path":"src/retired.ts","measure":"presence","before":1,"after":0}
```

The agent must inspect the complete file in one current span marked `deletable`. This limits a model edit to a single view of at most 12 KiB. The change names the full span and cannot combine replacement fields with removal.

```json
{"op":"change","base":"r0","edits":[{"span":"s1","delete":true}]}
```

`nymcode protocol --with-deletion` shows the extended schema without granting authority. For larger files within the source and patch limits, `nymcode check --patch` accepts one exact hunk removing the entire file, with `--- a/src/retired.ts` and `+++ /dev/null`. Git headers may include `deleted file mode 100644`. A partial hunk or a missing deletion grant stops the whole batch. The guest receives only files present in that revision. A receipt covers the frozen examples and selected paths.

## Receipt, review and cost

`nymcode review TASK_ID` checks whether the result still refers to the same sources, contract, build and seven-day freshness window. It displays observed behavior, the patch, scope and reasons. `nymcode explain TASK_ID` adds the trace. `nymcode tasks` lists historical outcomes without reopening projects. To bind your human decision to a reviewed candidate, supply its full 64-character ID and the actual time spent reviewing.

```sh
nymcode review TASK_ID --record revise --revision FULL_CANDIDATE_ID --review-ms 42000
```

In a terminal session, enter `/accept`, `/revise` or `/reject` for the selected task. Add the full task ID to select an earlier result in the same project. NymCode shows the behavior, patch, impact, original verdict and candidate ID. Review the displayed decision and type the fresh code to save it. Ctrl+C cancels. Buffered responses and recognized pastes are refused. A program able to simulate individual keystrokes is outside this protection. Changes to the reviewed inputs or receipt block confirmation.

The review in `nymcode explain ID --json` reports `time_source`. A manual duration has the value `reported`. Chat uses `prompt_elapsed` for time between delivery of the code and the final keystroke. This interval includes waiting and typing. Previous inspection and time spent outside the prompt are unknown. The two measurements have different meanings.

Review notes have [their own storage checks](../evidence/development/reviews.md). While the writer holds its lock, another process cannot use the pending decision. NymCode syncs the initial data and directory entry, reads back through the writer's handle, rechecks the inputs and then closes, syncs and verifies the JSON record. A failed save attempts to withdraw the new file. An interrupted save can leave an incomplete record. A complete note may survive a crash before the terminal acknowledged the write. Inspect the result with `nymcode review TASK_ID` before doing anything else. An unresolved record blocks use of the decision. `nymcode revisions TASK_ID` can still inspect an intact task history.

The feedback is a single local note. The values `accept`, `reject` and `revise` record human judgment only. They grant no execution or publication rights. `--from` opens a new task under fresh permissions for a current partial, failed or exhausted proposal. It refuses a closed decision, conflicting checks, changed permissions, unresolved effects, changed inputs or a different provider. It cannot recover a torn journal. [Guest reconciliation](RUNNER.md) handles one narrow lost-acknowledgement case.

Interactive chat starts with **No task limit**. The time, decision and edit ceilings are independently optional. Explicit flags and managed policy can set them. A JSON `null` for a task ceiling means it is unset. The non-interactive `ask`, `fix` and `run` commands default to 600 seconds, 12 decisions and 4 private changes where edits are allowed. Both paths default to 1,024 MiB of admission capacity. Each model request or client action is counted, including a rejected choice. Ordinary chat can answer from inspected references without running tests. For a checked change, the checker runs the registered set on the baseline before the first edit and on each installed candidate. `run` returns existing evidence for that revision. There is no rerun-until-green option. A child task displays its parent's elapsed time and decisions separately. Add attempts and review time when comparing end-to-end cost.

`--json` emits `bolt.event/1` JSON Lines with increasing sequence numbers and one `terminal` event on normal completion. A missing terminal event means **unknown**. The task receipt uses `bolt.receipt/1`. Small selections include the ordered path list in `receipt.scope`. A large selection may stream `scope_page` events before the terminal event instead. Each page has `task`, `base`, a zero-based `offset`, total `count` and up to 64 `paths`. In this case `receipt.scope` is null and `receipt.scope_pages` supplies `count` and `pages`. Check sequence numbers, task, base, contiguous offsets and final counts before using a streamed selection. A missing page leaves the scope unknown. Exported proof retains the complete array. See [large project journals](LARGE_JOURNAL.md) for storage and replay.

An attached session provides no usage or billing data to the controller. Unobserved values are unknown. A count of zero NymCode API calls says nothing about the external client's cost.

| Exit | Interpretation |
| --- | --- |
| 6 | Unresolved effect or inconsistent recovery. Withhold delivery. |
| 130 | Cancelled. |
| 1 | Required candidate behavior failed. |
| 2 | Blocked by scope, policy, isolation or unsupported input. |
| 3 | Time, memory, action or output allowance exhausted. |
| 4 | Provider unavailable or access denied. |
| 5 | Partial work or stale evidence. |
| 0 | Verified for the named contract, or answered for an investigation or utility command. |

For change jobs require both exit 0 and `status == "verified"` on the single terminal result. A successful doctor, export or cleanup cannot certify a patch.

## Local data

State is under `$XDG_STATE_HOME/nymcode` or `~/.local/state/nymcode` on Linux, `~/Library/Application Support/nymcode` on macOS and `%LOCALAPPDATA%\nymcode` on Windows. `--state DIR` overrides it. Use the same location for subsequent review, reconciliation and export. Keep it private, outside your checkout. Unix requires the state directory to be owned by you with no group or other access. On Windows use a user-private location. The alpha does not independently audit the Windows ACL.

Journals retain private patches, path identities, frozen cases, check observations, answer text, timing and effect records. The controller retains a goal digest in the journal. Attached clients and providers can have independent histories. Logs, receipts and exported patches may contain sensitive material. Credential-pattern screening is fallible. Review every export before sharing. Freshness expires after seven days. Use [private history maintenance](RETENTION.md) for explicit expiry, pins and removal. There is no automatic purge, encryption at rest or remote deletion. Keep any evidence needed for unresolved work.

A successful exact-text observation is written immediately. Its digest shares the next sync with an intent, private revision or prepared receipt. A power loss before that sync may discard the provisional observation. Failed checks and guest results have their own sync. The controller syncs an external intent before dispatch and a complete delivery before reporting success. Missing or corrupt frames cannot restore a verified patch.

A [session checkpoint](SESSIONS.md) binds the turn to the previous list and syncs the task start before attachment. For a local `ask --provider session` task without that checkpoint, NymCode writes the start frame immediately. A successful answer with no edits, checks or provider dispatch can sync the start, prepared receipt and delivery together. The writer holds an exclusive lock through replay and the last source check. A simultaneous review cannot consume a provisional answer. On a reported delivery or replay error, NymCode attempts to truncate only that delivery and sync the remaining history. A second storage failure makes recovery uncertain. Do not use an affected journal. Directory sync is supported on Unix. Native Windows durability remains unvalidated.

The local journal is bounded, chained and checked for accidental corruption. It does not authenticate the operating-system user against another process with the same rights. NymCode withholds incomplete deliveries and never restarts arbitrary commands from the journal.

### Read the token ledger

For a provider-backed task, `nymcode explain` associates each token report with a decision number, effect ID and timing span. A durable intent counts as an attempt even if cancellation prevents a response. A complete response can consume tokens even when the proposed action is unusable. Replay checks the ordered effects and reported totals. An attached client supplies its own inference and NymCode cannot measure that spending.

- `usage.input_tokens` and `output_tokens` sum only reported turns. Check `token_coverage.attempts`, `reported` and `complete` before comparing totals. An incomplete attempt can still cost money.
- `cached_input_tokens` is part of input. `new_input_tokens` is the remainder. `reasoning_tokens` is part of output. `non_reasoning_output_tokens` is the remainder. If even one reported turn lacks a detail, its aggregate and remainder are null. Inspect the individual spans for available values.
- `effective_cached_share` divides reported cached input by total input only with complete reporting and a nonzero denominator. Eligible-hit rate and actual billing stay unknown without an authoritative source. A controller-side match never establishes a provider cache hit.
- For observed reuse, read `usage.cache`. Coverage is the fraction of attempts that reported a cache count. A reported zero is a miss. A missing value stays unknown. The observed hit rate divides positive reads by reporting turns. The observed share divides reused tokens by input tokens within those turns. Partial observation cannot establish whole-session savings.
- `usage.transport` distinguishes the bytes in the context from the serialized model request. It counts measured request bodies, their combined size and observed response bytes. It excludes protocol headers and framing. Unknown sizes remain null. It does not estimate tokenization, inference or cost.
- Bedrock reports ordinary, cache read and cache write input separately. Version 2 budgets price all three. An unpriced cache category leaves a planning reservation open. Local-model counters come from the authenticated peer. These inputs have different origins and pricing terms.

Older receipts can lack per-attempt details. Use their matching build for contemporary review. The [Bedrock ledger](BEDROCK_BUDGET.md) describes separate spending reservations.

## Publication preflight

`nymcode review TASK_ID` shows the witnessed result, diff and the selected files that would change. A current patch has a `progress` event with operation `impact`. The `bolt.impact/1` report includes before and after lengths, content digests and octal modes, creation and removal absences, protected inputs, bounds of selection and the exact patch digest. Missing or stale evidence can leave a historical diff without a current impact report. The role names are based on the frozen test list and path rules. They cannot identify all generated files or prove that all dependencies were selected. An omitted directory counts as one omission during a walk.

For an independently verified forward change, run one of the following commands. The optional `--revision` takes the full candidate ID printed by review.

```sh
nymcode apply TASK_ID --preview --revision CANDIDATE_ID
nymcode apply TASK_ID --export-only /absolute/new/directory --revision CANDIDATE_ID
```

Both check current authority, recorded contract, evidence window, exact working inputs and reconstructed candidate. Preview rechecks after rendering. Export additionally needs the export right and writes a paired package with its own final check. A successful inspection or export returns `answered`, identifies the original `contract_status` and reports `checks_run: 0`, `applied: false` and `can_apply: false`. No project code runs during preflight.

A human feedback record, an exact revision argument and the managed `publish` right cannot prove exclusive checkout access. With neither preview nor explicit export, `nymcode apply` blocks without writing any project file. A concurrent writer could still change a checkout after preflight. No guarded host installation, backup or rollback is implemented.

Known tests, fixture paths, generated-file hints, manifests and project controls remain read-only. Select needed text inputs explicitly with `--read`. Named examples include `uv.lock`, `poetry.lock`, `Pipfile`, `Pipfile.lock`, `yarn.lock`, `bun.lock`, `Cargo.lock`, `setup.cfg`, `pytest.ini`, `tox.ini` and `Makefile`. Size and content screening still apply. Unknown lock files and binary `bun.lockb` are excluded. No package manager, build hook or configuration is executed on the host.

## Saved project changes

Trusted chat can save edits to existing eligible files. The journal stays locked until that installation settles. Before the first swap NymCode writes the original files and a sorted path list, checks their contents, then appends a durable `installing` record to that journal. It binds the candidate revision and the digest of the path list. After all swaps, the `installed` record binds the observed identities of the installed files after checking them against the staged files. The `project_save` span includes preparation, backup, the intent sync, installation and postimage checks. The final settlement sync and terminal rendering follow that sample. Cancellation or deadline exhaustion observed at that boundary keeps the save visible and prevents a verified verdict. Reading a saved task checks the original file bodies against the sealed manifest. A missing backup, changed index, torn settlement or unconfirmed save leaves the task unresolved. An older pair of installation markers is still readable. Even the loss of both legacy markers leaves a recovery hold if the backup survives. `nymcode recover` reports the install under the task ID. Keep the backup and inspect the checkout. No automatic retry occurs.

For an installed task, review reads the candidate, recovers the original bytes with the stored patch, verifies both revisions and rechecks the frozen evidence. Replacing a file with identical bytes can still expire this binding. The human decision is separate from the contract result. Acknowledging an unverified edit leaves it unverified. An explicit `nymcode export ID --unverified --out NEW_DIR` produces a forward package only. A stale or unresolved task cannot yield current impact, fresh acceptance or a completed export. Saving does not authorize reapplication through `nymcode apply`.

An impact event describes changed and protected files. More than 64 items in either group use preceding `impact_page` events with that group name, base, candidate, offset, count and ordered paths. The corresponding array on the impact report is null and the report includes `changed_pages` or `protected_pages` with page and item counts. Check every offset and count. Terminal output summarizes long lists and still displays the complete diff.

## Inverse patches

Before a change, use `nymcode export TASK_ID --out NEW_DIR --with-undo` for a forward and inverse pair. After installing a change independently, use `nymcode undo TASK_ID --out NEW_DIR` for a new observation and an inverse proposal alone. Use fresh absolute destinations outside the checkout. Both commands require export permission, the same verified task, a current contract and checker, and the seven-day evidence window. A partial patch cannot supply an inverse.

For private proposals the paired form requires the original working files. For a verified change saved by Trusted chat it requires the recorded installed candidate. The standalone form requires the recorded project root, exact selected **candidate** bytes and modes, and the original identity of every unchanged input. It rechecks the selected directory inventory, allowing only the expected creations and removals under the same parents. Some patch tools remove an empty directory and recreate it during installation. That changes its identity and blocks standalone undo. Export the pair in advance to retain an inverse for review. It reconstructs the old bytes from the recorded patch, checks the frozen evidence against those bytes, then reproduces both revisions in memory. A change to any input during preparation can invalidate the result. A completed proposal cannot promise that a later checkout still matches.

Review `candidate.json` for the required file manifest and `undo.json` for the two revision IDs, observation state, files to restore and files whose creation would be reversed. The inverse may propose removing an explicitly created file or restoring the original contents of a removed one. For the latter, check `recreate_deleted_files` for the original mode. A text patch alone cannot restore mode metadata. `undo.patch` is inert. No tests run on that inverse, which can restore the original bug. These commands acquire no exclusive control over the checkout. They leave working files, the index and refs alone.

The final `COMPLETE` marker detects accidental changes when checked against the files. Hash each part in order with SHA-256, prefixing each part with its eight-byte little-endian length. Use these sequences.

| Package | First part (UTF-8) | Remaining parts (file bytes in order) |
|---|---|---|
| Forward | `bolt.export/1` | `base.json`, `change.patch`, `receipt.json` |
| Paired | `bolt.export-with-undo/1` | Forward files then `candidate.json`, `undo.patch`, `undo.json` |
| Inverse | `bolt.undo-export/1` | `candidate.json`, `undo.patch`, `undo.json` |

A missing marker means incomplete. The local digest cannot authenticate the author.

### Inspecting a package

Run `nymcode verify-export TASK_ID --dir DIRECTORY` with the original private state and current export rights. Add `--expected-seal DIGEST` to require a previously recorded 64-character completion digest too. The command identifies the three package shapes, independently rebuilds the expected files from the current private record and checkout, and compares the exact bytes and directory membership. It checks the marker before and after inspection and rejects unexpected paths, links and extra files. Unix requires private ownership and non-executable file permissions. For a private proposal use the base checkout for forward or paired packages. For a saved Trusted change or a standalone inverse use the matching candidate checkout. The result records this in `matches_checkout`. Keep the package private and unchanged during the observation.

A successful comparison reports `matches_receipt` and the original `contract_status`. It runs no checks and never upgrades a partial proposal. A regenerated inverse can differ if diff generation reached its time bound. A mismatch blocks the result even if the two patches look equivalent. This is a local integrity check with fresh inputs. It cannot authenticate a receipt from a different machine or promise future currency.

To exercise both directions with Git in disposable dirty worktrees, run `python3 scripts/check_undo.py /path/to/nymcode`. The [six cases](../evidence/development/git-undo-repeated.json) cover LF, CRLF, UTF-8 and a missing final newline with separately staged bytes. Half change just the first of two identical lines. Git independently checks and applies each patch and inverse. The test confirms exact restoration of the working bytes and preservation of the index and refs. NymCode derives the zero-length side of a generated insertion or deletion from its running line offset. Incoming patches must already match all preimages and offsets. See the [paired repair and export measurements](../evidence/development/patch/README.md) for timings and memory on six file shapes.

## Independently check a retained private revision

A new report can add a counterexample after a repair is complete. Keep the original contract on disk. Use a second file with the original ordered examples followed by the additional cases. Select the original working tree and permissions again. NymCode can load the saved patch directly, including one from a failed intermediate attempt.

```sh
nymcode revisions TASK_ID
nymcode check --candidate TASK_ID --expected-revision FULL_CANDIDATE_ID \
  --base tests/fixtures/camelcase --file index.js \
  --contract tests/fixtures/camelcase/extended.json
```

Replace the task and candidate values with a local run of the [22-case example](../evidence/development/camelcase/README.md). Omitting `--expected-revision` selects the last private patch. A shortened ID or a task-relative `r1` is insufficient. `--patch` and `--candidate` are mutually exclusive. Use the same private state directory and controller build as the original run.

The new task has fresh limits, zero model requests and its own receipt. `parent.branch` gives the one-based position of the selected revision. `parent.status` describes the source task's final outcome. Its earlier revisions can disagree with that outcome. `parent.regrade` identifies this independent assessment and the prior checks, when available. The source task, review decision and original verdict stay unchanged. Retain each contract for subsequent review.

The checker validates the source journal through delivery and revalidates the current grant, policy, scope and original checks. It reconstructs the candidate and compares its full revision before starting project code. A proposal without a contract can receive its first check. Existing checks may be extended by appending calls, structural counts or previously selected regression files. Entry point, purpose, arguments, names, order, filters and all existing expected values must remain intact. Newly selected files require a separate, explicitly reviewed task.

The checker runs both baseline and candidate from scratch. It compares the original part of each new observation with any recorded evidence for that exact revision. An inconsistent observation withholds verification. An added failing requirement gives a failed grade and leaves the original patch available. An unresolved effect, stale source or incomplete journal cannot authorize a new run. The fresh result covers the selected checks and confers no authority to apply the patch.

### Repair under additional checks

A counterexample can lead to a new repair. Keep the original contract and the saved patch. Put the new **development** example in a separate contract, appending it to the existing list without editing earlier examples. Make a new request with the original provider, profile, model and source permissions. Use a separate budget for this branch. For example, with the public JavaScript fixture and a client connected on standard input, run the following from the repository root.

```sh
nymcode fix "Handle combining marks at digits and separators too" \
  --fork ORIGINAL_FIX_TASK_ID --base tests/fixtures/camelcase --file index.js \
  --contract tests/fixtures/camelcase/extended.json --provider session --max-edits 2
```

Use the original repair ID, even if an independent `nymcode check --candidate` helped identify the issue. Add `--at r1` to select its first attempt. An extended fork requires an earlier complete baseline and a checked private revision. It refuses a changed selector, reordered case, different expectation or replaced fixture. An ordinary `--from` continuation still requires the same frozen inputs. For additional regression files the original scope must already include them as read-only inputs.

The first edit allowance restores the patch. The new task runs the full extended contract on the sealed base and the selected private revision. NymCode checks every prior observation against the original digests, even if appending a function call shifts the row numbers of the structural checks. A discrepancy blocks the decision. New failures can inform a repair. A later edit gets another complete check. Its new receipt records `parent.extension` and keeps the restored observations in private history for replay. The original patch, reviews and receipt stay unchanged.

Keep independent grading examples separate. Include only examples approved for use in the repair loop. A provider may see their failure descriptions. Add fresh holdouts to judge the resulting repair.

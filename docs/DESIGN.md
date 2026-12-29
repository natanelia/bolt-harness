# First engineering ticket

The [Revision 2 PRD](PRD.md) sets the direction. This file describes the implemented preview. It covers a single controlled defect and a source reader. It makes no project-wide correctness claim.

## The witness

The original function filters the link origin only. After deleting B, it retains AB even though B is the destination. The checker requires AC to survive, the original ordered list to remain intact and a deletion of nothing to be a no-op.

| Input | Removed | Required result | Observation that distinguishes a bad repair |
|---|---|---|---|
| AB AC BA | B | AC | The original returns AB AC. Clearing everything loses AC. |
| AB AC BA | none | AB AC BA | An unconditional deletion fails. |
| BB AA AA CB | B | AA AA | A filter preserving two deleted endpoints keeps BB. A set conversion loses the duplicate. |
| BC DE EA AD CC DE | A C | DE DE | Both removed vertices matter at either endpoint. |

The host constructs 44 inputs in `src/checker.rs`. Case 0 is the report. The other 43 include empty graphs, duplicate removals, self-links, unrelated endpoints and the nine ordered pairs over A, B, C crossed with four removal sets. All comparisons preserve multiplicity and order. Each observation includes the post-call value of the original input.

The controller checks exact baseline behavior against a separate implementation of the **known defective rule**. A different failure, a missing row or a driver crash does not establish reproduction. It compares candidate outputs with an independent Rust oracle that removes an edge if either endpoint is absent from the new graph.

## One path

1. Select the single working file and record its exact bytes, logical mode and file identity. The root and leaf are opened through directory handles. Only the bundled baseline, including its CRLF form, is eligible for this change contract.
2. Bind the named contract, oracle, policy, controller source, locked dependencies, guest image and check inventory. Initialize the private journal before dispatch.
3. Validate an external diff, when supplied. Invalid paths, added tests, changed modes, extra files, binary data and unrelated changes stop before guest creation.
4. Start a fresh offline guest for the baseline. Compare its typed observations on the host. The controller alone determines whether the failure is the intended one.
5. Produce one candidate from the selected route. The private candidate is a manifest and an exact, round-tripped unified diff. No data is hard-linked to a working file.
6. Start another clean guest for the full 44-case candidate check. Revalidate the original working view and required evidence before accepting it.
7. Sync a prepared receipt and read it back privately. Recheck the evidence, source and clock. Commit an explicit delivery decision and confirm it by replay before sending the terminal event. Human feedback remains separate.

| Route | Input to the edit operation | Model allowance |
|---|---|---|
| `recipe` | Exact registered preimage and replacement | Zero |
| `agent` | Public failure, full revision and scoped byte span, followed by a schema-checked local decision | One deterministic fake service call |
| `external` | A unified diff produced outside the loop | Zero |

The different expression in `examples/python/agent.patch` was authored separately in this coding session. It exercises another valid patch shape. The suite compares the behavior digests of all three paths. Comparisons between live agents require separate trials.

## Authority and isolation

The Rust reducer proposes baseline, change, candidate or acceptance. A single foreground executor owns the task sequence and reserves a bounded number of effects. No provider, inferred project command, hook, repository configuration, Git executable or shell-selected tool participates in the loop. The pure predicate grammar is intentionally restrictive. It admits endpoint membership checks, Boolean operators, grouping, the identity result and the empty result. A new check family needs a new reviewed contract.

The current profile never runs arbitrary user programs. The [runner](RUNNER.md) adds a guest boundary even for the narrow inputs that the parser admits. Input cases and the language driver share a process in the guest. The expected values and comparison remain on the host. This combination relies on the fixed function envelope, a trusted driver, and a trusted local controller, daemon, kernel and emulator. The deterministic regressions are development fixtures. They are not hidden or sealed grading data.

## What the preview can establish

The [portable preview](../src/preview.rs) computes a four-bit table in the parser. Index 0 represents neither endpoint removed. Index 1 represents a removed destination, index 2 a removed origin and index 3 both removed. An admitted conjunction intersects tables. Disjunction takes their union, and negation flips all four bits. No interpreter runs on the host. After constructing the predicted table, the preview round-trips the exact diff and rechecks any input files. The candidate ID covers the full resulting file, including its original line endings and mode.

A matching table cannot certify that the target interpreter accepts the text or that the inputs remained unchanged. The actual checker runs the file in another VM and compares every typed observation independently. See the [TLA+ specifications](../formal/README.md) for the finite equivalence check and a replay of the CLI event order.

## Source and patch handling

- `bh ask` accepts a single explicitly named source file or Markdown file. It never walks the project. Nested repository boundaries and links are denied. A bounded Aho–Corasick scan shares one pass across independent literals. Each pattern has its own non-overlapping cursor and result cap. A second identity and content comparison checks freshness before the answer is returned.
- The read path restricts names and file types, withholds previews on sensitive patterns, and escapes controls and non-ASCII display characters. Paths, raw queries and source previews are not persisted by `ask`. Name and pattern checks can miss secrets. Use explicitly approved paths.
- Edit spans bind task, policy, full revision, path, byte bounds and preimage. No fuzzy matching or approximate offsets. External diffs must be text, contain one graph file, have exact hunk counts and have a final newline. Ordinary `---` and `+++` headers and a limited Git header are supported.
- The base is a sealed view of one working file. The controller does not read, rewrite or reset staged blobs, refs or unrelated files. It makes no point-in-time claim about a whole repository.
- A reported source change, missing file, different checker digest, expired receipt or missing result prevents a current positive verdict. A patch cannot select a different guest or change which tests count.

## Timing and cost

Durations are monotonic microseconds from controller startup. The Linux deadline also considers `CLOCK_BOOTTIME`. A span's queue time is the preceding blocking input's finish time. The gap records local controller work. Baseline and candidate are deliberately serial. QEMU wall and CPU time come from an outer launcher and `wait4`. Driver duration comes from one guest clock. Driver time overlaps the emulator interval. The report never adds those counters to the enclosing wall time.

The private receipt includes setup, testing, acceptance and the initial readback of the prepared receipt. JSON terminal `delivery_us` additionally covers the last decision write and replay. The measurement script uses a parent monotonic timer for the full process including rendering and exit. Manual review duration is absent until explicitly reported. The first valid candidate is timestamped when all evidence has been checked. A failed check cannot yield an eligible candidate. Eligibility is a historical milestone and can be superseded by a subsequent stop or source change. Every route is offline and bills zero. Local computing resources still count.

The initial benchmark uses clean VMs, a single worker per task and no speculative checks, check reuse, search index, warm pool or broker. The scheduler reserves 640 MiB for an isolated operation plus 128 MiB of safety headroom. Memory samples are separate values for the controller, emulator and guest worker. The emulator already contains the guest's pages. Missing dedicated workload counters are null.

## Receipt and recovery

The store uses an owner-only state directory on Unix. Defaults are `$XDG_STATE_HOME/bolt-v5` or `~/.local/state/bolt-v5` on Linux, `~/Library/Application Support/bolt-v5` on macOS and `%LOCALAPPDATA%\bolt-v5` on Windows. Windows inherits directory ACLs. Select a private local path. Only Linux x86-64 enables the execution profile.

A new 128-bit task ID gets one create-only journal. Each record has a magic version, sequence, payload length, previous-record SHA-256, typed JSON and a CRC32. A record is at most 96 KiB and a task is at most 192 KiB. The journal has a fixed maximum of 12 frames. Every intent is synced before contacting the runner. Settlement follows confirmed removal. An incomplete or inconsistent task is inspectable only as an unknown outcome. A fresh invocation never replays old commands.

The successful path has eight frames. The final two are `prepared` and `delivery`. The delivery frame records elapsed time and any late reasons for withholding the result. Missing the whole frame has the same effect as a torn write. Public replay returns exit 6. A valid delivery decision is a logical commit point. New events can still occur during synchronization, rendering or later human review. A fresh check of the working view and freshness window is required before export. A new bundle receives its `COMPLETE` marker only after a second such check. External consumers must treat an incomplete directory as unusable.

The journal stores the private working path, original approved fixture, patch, observation rows and timing. A seven-day freshness limit applies to local verification. There is no automatic purge or encryption layer. Move or delete completed state only after satisfying recovery needs. No credentials or external provider charges exist in this profile. Local checksums reveal ordinary corruption. A party able to rewrite the entire private store is outside the authenticity guarantee.

`bh review --bundle` reads four fixed, bounded files. It checks the export checksum, contract, manifest, exact diff and public before/after example. It returns `answered`, never a fresh verified job. A public receipt leaves the private paths, bodies and full row set behind. To regrade an export, run `bh check` on a matching source with the verified runner.

## Work after this preview

A broader Gate B needs independently verified Apple Silicon hosting, dedicated aggregate memory controls, further crash and disk-pressure testing, an explicitly selected and approved metered route, and a real project contract with pinned dependencies. The later gates need consented tasks, human review, independent evaluation and a soak test. Host apply, account changes, publishing and automatic learning have no activation path here.

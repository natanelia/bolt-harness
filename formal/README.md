# Model checking Bolt with TLA+ and tla-ts

Imagine the computer loses power just as Bolt finishes testing a patch. Can the next invocation safely say the fix was verified? TLA+ lets us describe the allowed steps and ask a checker to explore every reachable state in that description. A rule that must hold in every state is called an invariant. If it fails, the checker gives us the sequence of steps that broke it.

The [repair model](BoltRepair.tla) asks when a local result can be called verified or exported. The [journal model](BoltJournal.tla) asks what a fresh reader can safely conclude after a crash. The [output model](BoltOutput.tla) explores the order of writes, acknowledgements and shutdown. The [TypeScript model](filter.tla.ts) asks whether two witnesses distinguish every supported endpoint rule. The [recorded run model](BoltReplay.tla), [filter comparison](BoltMatrix.tla) and [recovery comparison](BoltRecovery.tla) connect these questions to the CLI.

We use `tla-ts` for both the TypeScript specification and the plain TLA+ files. TLC provides an independent check of the plain TLA+. Node, Java and the model checkers are development tools. The Rust executable works without them.

## A defect the model exposed

The earlier journal layout allowed the reader to treat the prepared receipt as the last record. A later interruption could downgrade it in a separate record. A crash or full disk between those writes left a readable success even if the final delivery decision was missing.

The `accept-prepared-on-restart` negative control restores that rule in a temporary copy of the model. It reaches the following counterexample.

| Step | Last durable event | What happened |
|---:|---|---|
| 1–6 | Baseline settled | The request started. The first guest ran with a recorded intent and returned a result. |
| 7–11 | Candidate settled | The patch was sealed. A second guest ran and its observation was recorded. |
| 12 | Receipt prepared | Both checks had returned. A late stop or source change could still prevent delivery. |
| 13 | Receipt prepared | The controller crashed before recording its final decision. |
| 14 | Receipt prepared | The weakened reader incorrectly returned verified. `CommittedDelivery` failed. |

The corrected [Rust writer](../src/engine.rs) synchronizes the prepared receipt and reads it back privately. It rechecks freshness, cancellation and budget, then writes a mandatory delivery decision even when the decision has no new reasons. [Public readers](../src/store.rs) reject a missing, malformed or duplicated decision. No task is dispatched again during replay. The positive path has eight records. A shortened path that stops before the first guest uses fewer records and still requires an explicit close.

The [Rust fault tests](../src/verification_tests.rs) exercise a prepared-only prefix, each earlier boundary, checksum damage and a late cancellation. The [binary guard suite](../scripts/guard_tests.py) checks 25 incomplete or inconsistent variants of a disposable copy of a successful journal, plus intact replay. This verifies the controller's interpretation of returned bytes. It does not test power-loss behavior of every storage device.

## Shutdown and slow output

The [Windows ARM investigation](../docs/PLATFORMS.md#windows-arm-shutdown-investigation) suggested a second question. How can Bolt wait for a healthy writer at shutdown without waiting indefinitely when a pipe fills up?

In [the Rust implementation](../src/sink.rs), a write counts as pending until the writer has flushed the frame or the write failed. Once there are no more producers, zero pending bytes lets Bolt join the worker. A failed flush cannot turn an otherwise successful command into a successful delivery. A plan also needs an acknowledgement before work can start.

The [output specification](BoltOutput.tla) represents one plan, a batch of progress, one terminal frame and the two barriers. It tries progress of 0, 160 and 161 KiB with final frames of 96, 97 and 257 KiB. The combination 160 + 96 must fit exactly. At 160 + 97 the controller has to reject the write. A timeout can win even if the last bytes were written and the acknowledgement is still in transit.

Both engines reach 37 distinct states. Seven negative controls independently break plan acknowledgement, the reserved space, total capacity, the exact-fit case, final confirmation, joining a stalled writer or joining a drained writer. The Rust test with a deliberately suspended writer and the [Linux test with a 4 KiB pipe](../evidence/platforms/linux-guard-tests.json) exercise the implementation. This model combines progress into one entry and assumes the current bounded task fits the message count limit. It abstracts away scheduling delays, allocator overhead, panics, OS shutdown and the mechanics of a terminal.

## Reproduce the checks

Start in a trusted Bolt source tree. Use Node.js 24 or a compatible version and Python 3.10 or newer. Installation acquires the locked npm packages. The model checks run locally in fresh temporary directories.

```sh
cd formal
npm ci --ignore-scripts --no-audit --no-fund
python3 check.py --quick
python3 check.py
```

The quick path checks the three protocol models and their negative controls. The default adds `filter.tla.ts`, including a deliberately weakened version. The TypeScript front end can take longer to initialize than the actual state search. A single TLA+ model can also be checked with `node node_modules/tla-ts/dist/cli.js -workers 1 -noGenerateSpecTE BoltRepair.tla`.

For the independent implementation, use the official [TLC 1.8.0 jar](https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar). The release run used OpenJDK 21. The driver checks the jar’s SHA-256 before running it.

```text
b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7
```

Use a fresh output path. No Docker daemon, working checkout, credential or model provider is needed to replay the archived public events.

```sh
python3 check.py --tlc-jar /path/to/tla2tools.jar \
    --traces ../evidence/acceptance \
    --matrix ../evidence/trials/filter-matrix.jsonl \
    --recovery ../evidence/platforms/linux-guard-tests.json \
    --out /tmp/bolt-model-results.json
```

Both engines must agree on the state counts and depth for each plain TLA+ model. The TypeScript model uses the tla-ts compiler and checker only. The driver rejects unsuccessful exits, unfinished searches, missing progress checks and unexpected coverage. For a negative control it requires the named invariant, an explicit counterexample and the invariant-violation exit code. Reaching a timeout or parser error fails the test. Shortest error paths can differ between engines when several transitions are enabled.

The [recorded results](../evidence/formal/results.json) contain input hashes, checker versions, coverage and counterexamples. Open the [offline report](../evidence/report.html#model-heading) to step through representative violations. To regenerate the input data on the approved Linux profile, run `scripts/gate_a.py`, `scripts/predicate_lab.py --live` and `scripts/guard_tests.py --live` as described in the [evidence guide](../evidence/README.md).

## Boundaries of the models

| Model | Inputs and checked properties |
|---|---|
| `BoltRepair` | One task. Three valid routes, a test edit, a changed diff and unavailable isolation. Four monotone stop signals can arrive between controller steps. At most two dispatches, one change and one fake decision. Success requires the specific baseline, a complete bound observation, the correct change, no pending effect and a current delivery. Export checks freshness anew. |
| `BoltJournal` | Each acknowledged write extends a prefix. A crash may expose a prior complete prefix or recognized damage. The model checks intent before dispatch, settlement before further work, blocked ambiguous outcomes, no automatic retry, explicit delivery and retention of a late stop. |
| `BoltOutput` | One writer and one controller. Successful delivery requires a flushed plan and result. Progress cannot consume the 96 KiB reserve. Every path reaches a shutdown decision, including a writer that never makes progress. |
| `BoltRecovery` | Reuses the journal model’s `Replay` action for 26 observed copies of a real eight-frame journal. Six cases have a valid intent as their last trusted frame. Each can represent a crash before dispatch or a lost acknowledgement after it. All 32 initial states must explain the review and export exits and any intact pending identity. |
| `filter.tla.ts` | All 16 deterministic functions from the two endpoint membership flags to keep or remove. Toggling any bit reaches every rule. Dropping the self-link test exposes the rule that keeps both A→C and B→B. |
| `BoltReplay` | One path per recorded task. The projection checks event order and IDs, dispatches, base and patch bytes, independent observations, invocation counts and the export identity. Every step must be enabled. The terminal status, counts and selected export must match. Duplicating the first dispatch violates `ValidStep`. |
| `BoltMatrix` | All 16 rules for each of Python, JavaScript and TypeScript. The 44 test cases are partitioned by the membership classes present. A separate TLA+ calculation checks every pass count and first failure against the recorded guest observations. |

Weak fairness of the progress action excludes an infinite sequence of idle steps. It assumes the environment eventually chooses a modeled response, failure or interruption. No wall-clock bound follows from that assumption. The stop set is monotone for one attempt. Broader reapproval, concurrency, metering and publication protocols need additional models. Revocation is a modeled guard. This offline build has a fixed compiled policy and no live authority service.

The recovery projection records the fault and affected frame, the two observed exit codes, and which pending effect the reader named. It checks exact effect identity privately and retains only its ordinal in the public result. A fully intact copy must review and export successfully. The 25 damaged or incomplete copies must refuse both operations. One negative control permits premature export. A second hides an unresolved effect. Both must contradict observations.

The CLI event projection infers preparation and delivery from a terminal receipt. The public stream does not instrument system calls. Actual storage behavior is exercised separately. Repair traces are a finite sample. The models do not establish full refinement of the Rust code, VM containment, runtime correctness of arbitrary expressions, security of an operating system or correctness on other projects.

The two-witness equivalence is specific to pure, order-preserving endpoint membership filters. It would miss input mutation, dropped duplicates, reordering and unrelated behavior. The checker always runs all 44 cases on both revisions. Static previews and model agreement never confer verification or publication authority.

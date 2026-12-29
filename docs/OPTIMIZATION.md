# NymCode 5.0 performance preview

[All paired timings and memory](../evidence/optimization/RESULTS.md) · [File tools and large reads](SEARCH.md) · [Build guide](BUILD.md) · [Offline execution](RUNNER.md)

The biggest measured reduction in elapsed time came from starting project checks in a fresh VM restored from an input-free Linux checkpoint. The scripted Python repair went from 34.9 to 11.6 seconds. Sharing validated source bytes had the biggest effect in the controller. A 61-file text repair with one rejected attempt fell from 290.6 to 57.1 milliseconds.

These numbers cover visible development fixtures on a shared Linux x86-64 machine. Each pair compares the earlier alpha.3 release with the alpha.4 checkpoint preview. The preview is experimental. Neither the production quality gate nor a cross-platform performance claim follows from these measurements.

## What changed in an attached task

A typical repair has to check whether the original files still match what the user authorized. On the 61-file text fixture, the final Linux preview took **57.1 ms** through process exit. The earlier build took **290.6 ms**. A 51-byte file dropped from 23.5 to 20.5 ms. The cost of repeated source checks scales with the selected bytes and number of actions. The local timings include a rejected change and a correction with a new handle.

The same optimization reduced a 61-file search and citation from 126.2 to 34.1 ms. Nine reads totaling 99,000 bytes took 31.5 ms, down from 94.1 ms. Reopening an existing repair took 19.3 ms compared with 25.2 ms. Each figure is the median of 100 fresh processes per build. Both builds delivered the same required answers or patches.

The official Codex client test is a useful limit on those savings. Starting the app-server through shutdown took 487.9 ms on alpha.3 and 481.2 ms on the preview. Launch through tool discovery took 322.7 ms in the preview. Four local tool calls took 51.6 ms together. The server processes and temporary profiles were new every time. The most relevant interval for a client that's already open is the four calls. This fixture uses the same official client and visible bad edit on both builds. It makes no model request.

Sampled controller PSS on the 61-file repair went from 3.67 to 3.04 MiB. For the Codex task, the controller recorded 2.57 MiB and the client reported a 52.07 MiB process high-water mark in the preview. Read these as separate medians. The results distinguish memory for the harness, the external client, and the emulator that executes project tests. They don't measure the maximum memory of a complete workstation.

Startup stayed roughly level. The median for `nymcode doctor` rose from 2.59 to 2.64 ms. Its p95 was 4.90 ms, down from 4.97 ms. Repeated process starts shared the filesystem cache. There was no attempt to flush the host's caches.

## What changed during project checks

An accepted guest-backed task measures the original assertion in one offline VM and the delivered patch in another. Timing includes the carrier and teardown. In the Python repair the client supplied two inspections and one edit. The JavaScript and TypeScript commands took external diffs from recorded tasks. Each of those commands used zero model decisions.

QEMU did less work. In the Python repair its two serial host intervals decreased by 24.8 seconds on average across completed pairs. Time outside QEMU rose by 1.5 seconds. In JavaScript, the two changes were a decrease of 15.0 seconds and an increase of 1.7 seconds. The [interval table](../evidence/optimization/RESULTS.md) reports both parts for each workload. It uses paired differences measured on the host. The lab cannot assign the entire remaining difference to any one cause.

The smaller runtime cost has a storage tradeoff. The compressed development image grew from 82,661,457 to 88,584,233 bytes. Uncompressed Docker save archives grew from 138,735,616 to 281,762,816 bytes. A larger carrier, guest memory and controller PSS describe different resources. The archive measurements exclude the storage overhead of a particular container engine. Allow extra headroom for image installation, separate tasks and cleanup.

**Availability.** The checkpoint profile is opt-in at build time. These preview binaries pin that profile. The earlier binaries and default source builds pin the original image. The two guest profiles and their checker identities are distinct. Keep a build with its matching guest and private state.

## Did the faster build check the right behavior?

In the timed runs, the baseline had to show the same assertion failure and adjacent passing tests as the recorded issue. On the delivered revision the entire original inventory had to pass without skips. Those results depend on an adapter running inside the project interpreter.

A [separate check](../scripts/check_examples.py) gave the exact measured revision and patch to `nymcode check` using the [Python](../examples/checkout/acceptance.json), [JavaScript](../examples/web/acceptance.json) or [TypeScript](../examples/catalog/acceptance.json) function examples. That checks expected outputs and unchanged arguments in Rust outside each guest. We used the Python fix itself as the controlled Python workload. We skipped a second full sweep that would have imported its patch with a different grant for `shop/shipping.py`.

The [six receipts](../evidence/optimization/examples/) cover both builds. Python has five examples, JavaScript has five and TypeScript has seven. The preview passed all three groups. Alpha.3 passed the Python and JavaScript groups. During the extra TypeScript check on alpha.3 the baseline returned seven expected outputs. The candidate ran out of time and has no grade. Its [trace](../evidence/optimization/examples/typescript-control.trace.jsonl) records the failure. Compilation and formal checks were active on the same host, so this result cannot establish how often a quiet host would time out. There was no retry. The preview's remaining TypeScript check ran after those jobs ended.

The examples are visible and overlap the project tests. These cross-checks used the same delivered bytes with zero model decisions. The additional VM work is separate from the timed commands.

The [offline audit](../scripts/check_performance.py) rebuilds each synthetic input tree or reads the packaged example trees. It computes expected contract identities from the test file and checker. For the function examples it reconstructs the expected return values and arguments for **every case** and compares the resulting digest to the receipt, even if the receipt says everything passed. It also checks identities for the [stale-link example](../tests/fixtures/lanes/acceptance.json). The [negative controls](../scripts/test_performance.py) include a false success summary over incorrect results and a receipt covering the wrong selection.

## One repair through three routes

In the [lane fixture](../tests/fixtures/lanes/graph.py), removing B from AB, AC and BA used to leave AB and AC. Filtering both ends of each connection leaves AC. The [six frozen examples](../tests/fixtures/lanes/acceptance.json) require the previous snapshot to remain unchanged and also cover a no-op, a self-loop, several removals, duplicate links, ordering and an empty graph.

All three routes independently reproduced the old output and delivered the [same patch](../evidence/optimization/lanes/patch/change.patch). These are individual controller observations. Each trace records setup, session waits, edits, each isolated invocation and the checker's scope. A client decision includes any time spent waiting for that client to take the next action.

| Trace | Client decisions | Guest checks | First eligible | Receipt | Sampled controller PSS | QEMU peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Attached Codex conversation](../evidence/optimization/lanes/agent.trace.jsonl) | 2 | 2 | 37.537 s | 37.543 s | 2,616 KiB | 175,968 KiB |
| [Scripted repair after a failed edit](../evidence/optimization/lanes/checks/scripted.trace.jsonl) | 3 | 3 | 12.259 s | 12.262 s | 2,620 KiB | 176,296 KiB |
| [Imported diff with a required revision](../evidence/optimization/lanes/checks/correct.trace.jsonl) | 0 | 2 | 6.858 s | 6.861 s | 2,596 KiB | 176,348 KiB |

The attached session spent 25.125 seconds awaiting two client decisions, 4.649 seconds in the baseline check and 7.422 in the candidate check. Client waits include orchestration. No separate model turn or paid endpoint was launched by NymCode. Subscription cost is unknown. The fixture and expected result were visible, the inputs were small and human acceptance has not been measured. The timings give no estimate of coding ability on unseen tasks.

The checker rejected both [clearing every link](../evidence/optimization/lanes/checks/clear.jsonl) and [returning AC after modifying the original graph](../evidence/optimization/lanes/checks/mutate.jsonl). Each passed only two cases. The [wrong revision](../evidence/optimization/lanes/checks/stale.jsonl) reached no VM. The source stayed untouched. The [offline audit](../scripts/check_performance.py) checks task IDs, expected and observed examples, the preview checker and identical bytes across the export and independent diff.

## Native binaries

Every binary is smaller than its corresponding alpha.3 build. Sizes exclude the separate guest image, licenses and ZIP or TAR packaging. The comparison uses the same Rust and Zig versions. For macOS these are individual architecture slices before combining them into a universal executable.

| Target | Previous bytes | Preview bytes | Change | Validation |
| --- | ---: | ---: | ---: | --- |
| Linux x86-64 | 2,993,224 | 2,711,896 | −9.4% | Native CLI, Codex protocol, project VM |
| Linux ARM64 | 2,523,368 | 2,241,904 | −11.2% | Emulated Linux CLI |
| macOS ARM64 | 2,480,688 | 2,200,016 | −11.3% | Cross-build and 533 ad hoc code pages checked |
| macOS Intel | 2,829,024 | 2,546,440 | −10.0% | Cross-build, system libraries and loader checked |
| Windows ARM64 | 2,407,424 | 2,124,800 | −11.7% | Wine on emulated ARM Linux |
| Windows x64 | 2,912,256 | 2,630,144 | −9.7% | Wine on x86-64 Linux |

The [build record](../evidence/optimization/platforms/builds.jsonl) gives the hashes and compiler versions. The Mac builds emitted a missing Apple SDK warning. Neither Mac nor Windows has native runtime performance data. The CLI on these platforms supports attached clients, read-only answers, private edits and literal checks. Executing selected project code requires the separate Linux x86-64 profile.

## Where the time went

### Live source checks

A live task already owns the approved working bytes. The controller now reopens each selected path and compares all bytes in chunks of up to 16 KiB. An exact match lets NymCode reuse that text's UTF-8, sensitive-content and content digest checks. It still checks the root, selected directory membership, absent targets, file type, identity, hard links, length, mode, end of file and the stability of the open handle and directory entry. Replacing a file with equal bytes or changing one byte while restoring the modification time invalidates the task.

Revisions share immutable file bodies. A batch validates the replacements and constructs each changed file in one forward pass. Applying a unified diff advances through the original lines with a cursor. The former slice table could take 2 MiB for a 128 KiB file made entirely of newlines on a 64-bit host. The actual saving depends on the line count. A recovered task has no trusted live byte comparison. Review, continuation and export still rebuild their inputs from the host.

### Disk syncs

A successful local text observation can share a durability barrier with the following journal entry. Every record is still written and chained in order. Failed observations, guest results, private revisions, intents, settlements and delivery keep their immediate sync. A crash can discard an observation that has yet to reach the barrier. A journal with a hole cannot authorize delivery or export.

On Linux, [a separate syscall trace](../evidence/optimization/syncs/report.json) counted ten successful file syncs in alpha.3 and eight in the preview for the same failed edit and correction. Traced runs are excluded from speed measurements. See the [Flush model](../formal/Flush.tla) and [recovery tests](../tests/source/workspace.rs).

### Checker identity and client history

The old executable contained the source of the controller for computing its checker ID at task startup. [The build script](../build.rs) now binds the input names and bytes once. At runtime the checker binds that identity to the approval policy, guest profile and exact image ID. A separate implementation in [the packager](../scripts/package.py) enumerates the tracked sources and verifies the compiled identity in every executable. The [evidence audit](../scripts/check_performance.py) requires this checker in the receipts. A source ID establishes consistency. It gives no publisher identity or proof of safety.

Attached clients already own their transcripts. NymCode keeps the metadata required to resolve edit handles, recognize repeated results and deliver cited answers. The client receives the full approved excerpt. The standalone route keeps its bounded context for future model requests. Neither path gains permission to send new data.

### Project execution

The [optional checkpoint image](RUNNER.md) captures Linux at a clean wait point before task bytes, an interpreter or a worker are present. Each baseline and candidate starts in a fresh, separately metered VM. The image is read-only. The supervisor verifies a bounded archive, reseeds the random generator and sets the guest clock before starting the worker. The image also precompiles additional Python standard-library modules needed by the test adapter. The old image boots a new Linux kernel every time. The whole-profile comparison includes both changes and the controller changes.

All project execution here uses a single emulated CPU with QEMU TCG. Docker is the local rootless carrier. Hardware acceleration and a shared warm worker were not used. A checkpoint shares the original kernel boot identity and address layout. The [probe results](../evidence/optimization/guest-probes.json) cover selected boundaries in synthetic cases. Two distinct random samples cannot prove the quality of reseeding. A security review and native platform validation are still required. Full boot remains the default Cargo choice.

## What each workload exercises

| Workload | Acceptance |
| --- | --- |
| Local readiness | Start `nymcode doctor --json` with a disposable state path. No authentication probe. This measures process startup and capability reporting. |
| Search and cite | Search a 61-file selection for a unique literal, inspect the exact line and return a current citation. No project execution. |
| Nine source reads | Request nine 200-line excerpts totaling 99,000 bytes and validate all nine references. |
| Model-free text check | Apply an existing diff privately and check three exact literal counts before and after. |
| One-file and 61-file repairs | Three scripted decisions. An inspection, a bad replacement and a corrected replacement using the fresh handle from the failure. Both builds must reproduce all three grades and identical final patch bytes and revision. The selected sources total 51 and 369,651 bytes respectively. |
| Review | Create a new 61-file repair for each attempt, then time the separate review process through exit. Each row keeps setup time separately. Human review was not timed. |
| Codex client | Start the official local app-server with disposable state, open an ephemeral thread and issue four MCP tool calls. Include discovery, the rejected edit, correction and client shutdown. The version probe and creation of the synthetic source are outside the interval. No login, credentials or `turn/start`. |
| Python fix | Reproduce a voucher incorrectly covering shipping. Script the two inspections and exact edit through `--provider session`. Require the expected four-test inventory and preserve shipping thresholds and empty orders. |
| JavaScript and TypeScript checks | Import the earlier patches for URL construction and catalog search. The named assertion must fail on the base. The same inventory must pass with no skips. The suite observations are in-process evidence subject to [the adapter limitations](CONTRACTS.md). |

## Experimental controls

We compare the packaged static x86-64 Linux binaries in one environment. Every condition has one excluded warm-up pair and a seeded, balanced schedule of 100 pairs. Ten conditions completed all 100 pairs. To shorten the run we stopped TypeScript after pair 40. The first 40 pairs were retained in the original order. TypeScript is an exploratory sample. The paired workloads ran serially. Each uses fresh processes and private state, with shared host filesystem caches. Each guest-backed workload has a 180-second task deadline with separate per-process and VM limits. A missing terminal record or unresolved effect stops the experiment. A confirmed failure remains in the workload. A success must agree with the independently recorded observations. Receipt readback via `nymcode explain` happens outside the guest timing interval.

The raw files include clock readings, build hashes, CPU quota and the available environment counters. Host pressure interfaces may be unavailable. An empty pressure map means unknown. Cgroup records describe the surrounding environment. They are unsuitable for attributing a peak to NymCode alone. The reported p50 and p95 use the nearest rank among completed attempts. The guest table reports observed durations separately from a mean that charges all attempts, including the full deadline for a missing result. Overlapping measurements are kept separate.

### The interruption

The TypeScript comparison stopped during the second half of pair 11. The preview had returned a verified receipt. The alpha.3 task's journal contained an intent without a settlement. NymCode reported an unresolved effect on restart. A [local lifecycle record](../evidence/optimization/interruption/) showed the exact guest was destroyed. Its process exit cannot establish a check outcome.

We preserved the original recording, withheld that control outcome and used its full 180-second deadline in the penalty mean. No wall time was reconstructed. The experiment continued with the originally scheduled pair 12. The interrupted control remains in the denominator. Comparisons that require two completed outcomes exclude that pair. Separate [supervisor failures](../evidence/optimization/blocked/) affected control attempts 20, 26 and 36. Trace 20 reached the candidate. The other two stopped during baseline. The archived data do not establish a more specific cause. These three attempts have measured wall times and a full deadline penalty. All 40 preview checks and 36 of 40 controls verified. A workspace disconnect is a limitation of the experiment and gives no evidence of a reliability difference between the builds.

The [lab snapshots](../evidence/optimization/lab.jsonl) distinguish live processes from process-table entries awaiting collection. This lab's PID 1 is `tail`. Orphaned container runtime helpers accumulated as zombies. They release their address spaces but consume process slots. This host is unsuitable for a long-duration retention claim. Use a host with a functioning init or equivalent child reaper before running a soak test. The measurements do not establish an upper bound on whole-workload memory.

### Limits

The paired order controls some drift. Repetitions of one fixture are still one task, and the machine is shared. We did not measure token cost, human acceptance, review quality, model decision time, native Windows or Apple Silicon speed, or 14-day regressions. The figures cannot support a production speedup claim or an efficiency default under the [PRD](PRD.md). The official client test checks protocol behavior only. No inference was requested from the subscription by these benchmark programs.

## Reproduce

Run these from a trusted source copy with Python 3.11 or later. Use fresh output names. The paired runner requires the earlier and current binaries as separate inputs. The bundled [raw records](../evidence/optimization/) can also be checked without either executable.

```sh
python3 scripts/check_evidence.py
python3 scripts/check_performance.py
python3 scripts/test_performance.py
python3 scripts/report_performance.py
python3 scripts/test_search.py

python3 scripts/compare.py /opt/old/nymcode /opt/preview/nymcode --case context --pairs 100 --out context.jsonl
python3 scripts/compare.py /opt/old/nymcode /opt/preview/nymcode --case codex --pairs 100 --out codex.jsonl
python3 scripts/compare.py /opt/old/nymcode /opt/preview/nymcode --case agent --pairs 100 --out agent.jsonl --keep-warmup first-agent
python3 scripts/check_syncs.py /opt/old/nymcode /opt/preview/nymcode --out syncs
python3 scripts/check_lanes.py /opt/preview/nymcode --out lanes
python3 scripts/check_examples.py /opt/old/nymcode /opt/preview/nymcode --out regraded
```

Use `python3 scripts/compare.py --help` for the full list. The Codex client case needs a compatible official CLI. The sync count uses Linux `strace`. The four project execution conditions, example verification and stale-link checks require the matching guest images and local isolation profile. Regrading reads the bundled trial identities and requires the two exact recorded executables. It attempts six model-free commands, each in two fresh VMs. It stops on an unexpected result. Use a quiet machine. Software emulation can take several hours for the complete paired trial.

## Model context and request assembly

Each provider-backed task stores up to eight serialized recent observations in a 54 KiB window. The controller drops the oldest complete observations first. If the current result and mandatory fields do not fit, the next request stops. At a private edit NymCode removes outdated evidence and reissues eligible handles against the new revision. Requests preserve the original instructions, goal, scope, agreed checks, active revision, remaining allowances and any pending explanation. An attached session keeps the transcript in its own client.

When a model asks to inspect the same evidence twice, the second read still runs, counts toward usage and triggers normal progress checks. NymCode can move a tracked observation to the end of the window only when the complete serialized result and lookup identities match. The next prompt carries one copy and an `unchanged_read` flag. A rejected lookup, a live host read, a change or a command never qualifies. A new revision clears the flag and requires fresh handles.

The provider client compiles its own fixed request fields on first use. Every turn fills one JSON string field with the current projection. An unchanged fragment on disk or in another process grants no reuse. NymCode repeats outgoing screening, authorization and request hashing. `nymcode explain` records model context assembly separately from provider preparation and response time. See [serialization measurements](../evidence/development/projection.md) for the benchmark, overheads and limits.

Project conversations put the folder and permission fields first, followed by the current question and conversation, revision and evidence, then optional help and changing allowances. Within each group keys are sorted. Other request types keep their canonical order. The latest permission is always sent and enforced. The window never pads a request.

In the [terminal regression](../scripts/check_conversation.py), eight different read-only questions on one 49-file fixture gave 16 requests. Across the 15 adjacent pairs, the combined identical leading bytes rose from 36,309 with sorted JSON to 47,565 with grouped JSON. The later requests totaled 52,998 UTF-8 prompt bytes under either ordering. The test reconstructs the old key order using exactly the same fields and actions. It excludes the transport and output schema. The comparison measures prefix identity only. The model is scripted, so neither cache service behavior nor effects on answer quality or bills can be inferred.

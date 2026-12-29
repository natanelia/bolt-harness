# Timing and memory evidence

`nymcode explain TASK_ID --json` emits one progress record per obligation and operation. The terminal receipt contains the longest single operation and a separate critical path. The two identify different opportunities for reducing latency.

## Timing

- Operation identity is the pair of task ID and sequence number. Parent IDs are one-based sequence numbers in the same task. NymCode captures dependencies at the start of an operation. The next synchronization point depends on all completed branches.
- All host timings are monotonic microseconds. A decision gap starts when the last parent finished. Uninstrumented time is unknown. A session interval includes the client's own compute, transport and idle time. It cannot identify human review time. Review durations are reported separately by the reviewer.
- Each operation contributes its own elapsed time plus the largest dependent cost among its parents. Two parallel ten-second operations can contribute ten seconds to that path. The measured elapsed time remains the wall-clock result. The difference includes uninstrumented gaps, setup and durability barriers. Tool durations alone cannot establish an end-to-end improvement.
- First-byte measurements are subsets of request durations. A model request includes inference, client processing and transport. Billing can remain unknown. QEMU and its driver execute inside the guest interval. Do not add their times to it or subtract timestamps from different clocks.
- A failed grade remains in the trace after a successful repair. First eligibility measures the first fully passing private revision. Qualification and time to human acceptance need independent review.

### Cost of a rejected edit

`nymcode explain TASK` and `/why` show the time spent checking each private revision on the longest dependency path. A `check_work` event links the per-revision durations to `timing` span IDs. `dependent_us` counts structural checks, baseline or candidate observations, grading and recording. This includes guest setup inside a check interval. Shared launcher setup, model decisions, editing, human waits and gaps stay outside these totals. Never add the subtotal to the full path.

`rejected_us` counts the subset for edits with a recorded assertion mismatch. An interrupted check, an unavailable grade or a mismatch on the base cannot contribute. A baseline match means NymCode reproduced the expected starting behavior. Only the terminal event gives the verdict. The breakdown describes historical observations and confers no authority to run an earlier revision.

### Deadline accounting

The elapsed total in the receipt uses the longer of the monotonic task interval and elapsed time on a clock that includes system sleep. Linux uses CLOCK_BOOTTIME, Darwin uses CLOCK_MONOTONIC_RAW and Windows uses GetTickCount64. Windows timer granularity depends on the system. Civil time dates receipts and controls evidence expiry. Individual operation spans retain their original monotonic clock and can exclude sleep. If the deadline sample is unavailable or precedes its starting point the task stops. Cancellation has priority over exhaustion. A lost remote acknowledgement can still leave unresolved usage.

Shorter limits on guest commands, browser callbacks, credential helpers, HTTPS, the optional CLI and local peer handshakes use the same platform clock. The controller checks again before accepting an HTTPS reply. These checks bound new work and accepted replies. They cannot prove when a remote service stopped processing. Unsupported systems use a civil-time fallback alongside the monotonic task budget. Native sleep and resume testing on each target remains part of host qualification.

### Request timing

Direct ChatGPT requests can emit one `receiving` progress event on the first nonempty decoded text fragment. The event contains only `turn` and `first_text_us`. It carries no action, partial output, usage claim or approval. The controller queues it in sequence, reserves a separate slot for completion, settles a known outcome before waiting for the output barrier and checks for cancellation while waiting. A partial or inconsistent response still cannot dispatch a tool. The timing of the notice is distinct from the first HTTP body byte and from the final decision.

A [local PTY test](../evidence/development/first-text.json) sent the first fragment of a scripted action, then withheld the second until the status line appeared. With 100 pairs in randomized order, the complete terminal line arrived in 1.07 ms at p50 and 3.63 ms at p95. For JSON Lines the figures were 0.97 and 3.45 ms. Each arm had one excluded warmup. The clock starts before the local peer writes the first text delta and ends on the PTY read containing the line terminator. The measurement includes loopback delivery and parsing. It excludes model generation, the login prompt, remote network latency and terminal emulator painting.

The test used the optimized checkpoint unit target from `d6b5d7d` on shared Linux x86-64, kernel 6.18.64, Xeon Platinum 8573C, four CPUs of quota and Python 3.12.14. Only the unit executable supports the synthetic issuer. Both changed and lost completions produced a notice and no edit. Overload and an unsupported tool produced no notice or edit. To repeat with the [local login setup](BUILD.md#test-direct-chatgpt-sign-in), add `--release` to the unit build and run `python3 -EsB scripts/bench_first_text.py --unit "$unit" --samples 100 --out first-text.json`. The driver defaults to three pairs for a quick check.

In `nymcode explain`, `response_clock` identifies where a response was observed. Each duration starts at the corresponding request, CLI launch or guest attachment. A missing clock means the timing is unavailable or from an older controller with a different epoch. NymCode excludes it from aggregates.

- `http_body` records when the HTTP reader first returns nonempty bytes. `headers_us` separately records receipt of the response headers. For direct ChatGPT, `first_text_us` records the first nonempty decoded text event. A heartbeat can arrive earlier. NymCode waits for complete, checked output before accepting any action.
- `local_frame` records the first byte of a local peer's reply length, before content authentication. `cli_stdout` and `guest_stdout` refer to the first observed stdout bytes. An attached session only reports a whole-message wait.
- `critical_path.included_in_model` contains separate sums and sample counts. All these phases overlap. Missing values are unknown. These counters measure when NymCode observes data. Provider computation and visible terminal rendering need separate observations.

## Memory

At task start and finish, the controller records a platform sample. Missing counters are JSON null. Peak counters have different time windows and memory domains.

| Counter | Meaning |
| --- | --- |
| `controller_pss_peak_sample_kib` | Highest sampled proportional set size of this Linux process. Sampling can miss short peaks. |
| `controller_vmhwm_estimate_kib` | Linux process high-water estimate. A reused terminal may already have a higher peak from a previous task. |
| `host_start.cgroup_v2` and `host_finish.cgroup_v2` | Current and lifetime peak, limit, high threshold, swap, pressure stall totals and OOM counters where available. May include other work or omit guest services. |
| `macos_footprint_bytes` and `macos_peak_footprint_bytes` | Process physical footprint and lifetime peak from Darwin resource usage. Host pressure level is a separate system signal. |
| `windows_working_set_bytes` and `windows_peak_working_set_bytes` | Working set and lifetime peak for the controller. |
| `qemu_peak_rss_kib` and `guest_worker_peak_rss_kib` | Separate maxima reported by the launcher and guest. Worker pages also contribute to QEMU. |

On Linux, admission checks available memory and the tighter remaining high or hard limit on the visible cgroup ancestry. On macOS, free and inactive pages are an estimate. Critical system pressure blocks new work. On Windows, available physical memory comes from GlobalMemoryStatusEx. The local model budget includes its declared reservation, controller and margin, plus the guest requirement when selected. These are admission checks. Dedicated whole-workload enforcement remains unverified, and the receipt exposes `aggregate_enforced` accordingly. The VM retains separate hard limits.

## Shared memory admission

Run participating coding tasks with the same private `--state` directory and `--pool-mib` on the same machine. For example, on a host with sufficient headroom, two workers requesting `--pool-mib 1408 --memory-mib 768` can each reserve a 640 MiB check envelope with a single 128 MiB pool margin. A third check cannot fit. The per-task limit still needs to cover its own envelope and margin.

The option covers `ask`, `fix`, `run`, `check`, applied private recipes, and coding tasks created by chat or the MCP server. A preview, an idle terminal and ordinary read or search commands do not hold a slot. Volatile requests cannot join the pool. Programs which do not supply this option, other state directories and unrelated workloads are outside its accounting.

| Foreground phases | Peak reserved per participating task |
| --- | ---: |
| Controller with text checks, direct HTTP or attached session | 32 MiB |
| Optional external CLI route | 384 MiB |
| Isolated checks, with or without a sequential CLI call | 640 MiB |
| Persistent local model | Add the declared model MiB to the foreground peak |

The controller acquires one slot after source and contract selection and before any model or guest dispatch. It retains it through the task, including waits for an attached client. The smallest ceiling requested by any live participant applies. Every new reservation must fit its own limit, the sum of live reservations plus one safety margin, and independently the sampled host headroom. The sample already reflects some current participant usage. NymCode avoids summing it with the reservations. Unknown headroom blocks admission. The local peer declaration remains an operator estimate and shared weights are conservatively reserved by each participant.

The plan and receipt's `memory.pool` preserve peer count, effective ceiling, existing reservations, incremental peak, margin and the separate host sample in MiB. Replay validates the arithmetic without reviving the reservation. If another participant is updating reservations, NymCode briefly waits for the accounting lock. It makes at most 16 further attempts within a 32 ms window, with requested pauses of 0.1 to 2 ms and cancellation checks in between. Actual wake-up time depends on the host. It rechecks the lock identity and reads current reservations after acquiring the lock. A lock that remains busy, insufficient capacity or all 64 slots in use returns exhaustion before any decision. No task waits for a participant to finish or reruns a refused operation. Unsupported locking or unrecognized pool data blocks operation. Without the option, no scheduling files are opened.

In a [paired Linux trial with 3,100 requests per build](../evidence/development/admission/README.md), the bounded wait let 551 additional requests finish within the same configured limits. With four simultaneous requests and room for four, every batch filled all four slots. Median time to admit or refuse the entire group rose from 8.65 ms to 9.81 ms. This measures simultaneous starts and local answers. It excludes model and guest execution.

In [two paired guest trials](../evidence/development/guest-capacity/README.md#completed-pairs-on-26-december-2026), starting independent jobs together shortened the time to both results by 6.2 s for JavaScript and 28.5 s for TypeScript. Each individual answer took longer and the two jobs reserved twice the capacity. This diagnostic has one pair per language. Checks within a task still run in sequence.

The private `memory-pool-v1` directory contains an empty coordination file and at most 64 empty lease files with random IDs and numeric limits. An exclusive gate serializes admission. The OS releases the per-task lock when the controller exits, including after a crash. A later admission reclaims abandoned empty files after independent identity checks. Use a local filesystem with reliable locks and a private state directory. Separate locks cannot establish that a guest stopped, that a remote call settled or that a disconnected model unloaded. Reconcile unresolved effects independently. The admission calculation cannot enforce memory consumption, preempt other programs or account for an external session client's model. `aggregate_enforced` remains false.

## Guest timing

On Linux each guest span includes host times for bounded input packing, the engine checks before dispatch, Docker container creation or restart inspection, attached execution and verified cleanup when reached. The engine and container probes during teardown are charged to cleanup. `engine_check_us` can be absent on older records. The critical path shows their totals under `guest_host_intervals`. Attached execution includes emulator startup and runtime, guest work and some daemon overhead. QEMU and the driver report their own durations inside this interval. Adding them to host time would double-count the work. The observed CLI wall time also includes process startup and final output.

Use `python3 scripts/check_groups.py PATH_TO_BH --language python --variant correct --out FILE` for a focused offline measurement on a configured guest host. With no filters the test exercises both correct and wrong fixes in both runtimes. The result includes the raw guest spans, external wall time, a review-command interval and drift checks. Human review and inference are absent.

## Large subprocess streams

The VM protocol requires complete stdout and stderr. An incomplete stream cannot establish a pass. The optional Codex adapter uses stdout for protocol data and stderr for diagnostics. It drains them independently and stops on missing protocol bytes. Optional diagnostic loss alone does not discard a complete protocol reply.

In `nymcode explain`, `bytes_out` and `bytes_err` count observed bytes. The `truncated` flag covers both pipes. `stdout_lost` and `stderr_lost` describe a discarded suffix as a half-open byte range. For optional diagnostics, `diagnostics.lost` describes the gaps between a 4 KiB prefix, a rolling 32 KiB suffix and an optional 16 KiB failure region. Raw windows are temporary. Their bytes are never journaled, sent to a model or printed. NymCode withholds diagnostic classification on invalid UTF-8, display overrides or a potential secret anywhere in the stream. Memory limits apply independently of newline positions. The full protocol response has its own bounded staging allowance.

Run `python3 scripts/check_duplex11.py PATH_TO_BH --out FILE` with the Linux x86-64 alpha.11 binary and a PTY for one 500 MiB diagnostic line and simultaneous 500 MiB lines on both pipes. The terminal timing covers the native cooked echo while a command runs. It is distinct from the idle editor redraw tested by `scripts/check_chat.py`. These tests use a temporary synthetic adapter with no provider connection.

On this Linux x86-64 workspace, the [development run](../evidence/development/streams-500.json) recorded 100 cooked PTY echoes at distinct points during one 500 MiB line. Median latency was 75 µs and p95 was 2.284 ms. Independently sampled controller PSS ranged from 3,724 to 3,744 KiB. A credential marker at the end withheld classification of a much earlier diagnostic. The command took 5.97 seconds. The two-pipe run stopped with an unresolved effect after 5.46 seconds. These timings include the synthetic Python client, terminal interaction where applicable and normal task work. PSS excludes that client. This is one local stress run without human review or live inference.

## Historical task pages

Run `python3 scripts/bench_history.py PATH_TO_BH --control PATH_TO_ANOTHER_BH --out FILE` to generate 10,000 real, short local session journals in a temporary directory. The benchmark removes the original input, requests the newest ten journals in 100 fresh processes per arm, and checks every page against independent file timestamps and IDs. A freshly inserted task must appear at the front. After the last frame is deliberately damaged, its historical result must become unknown. The test does not access real task history or dispatch a provider.

The [first paired Linux trial](../evidence/development/history-entries.json) changed metadata lookup to a no-follow directory-entry query and allocated IDs only when an item could enter the bounded selection. The first page fell from 39.51 to 36.74 ms at p50 and from 71.90 to 57.96 ms at p95. Both arms missed the 50 ms target. The OS directory cache was warm, and command time includes process startup, journal validation, rendering and exit. Listing history does not establish current evidence.

## Optional CLI cancellation

On Linux and macOS the explicitly selected legacy Codex CLI adapter uses a separate process group. On cancellation it checks that the child is still waitable, signals the group before reaping the leader, and leaves unconfirmed usage outstanding. If the CLI exits while another process holds open a pipe, NymCode gives the readers 750 ms to finish draining the kernel buffers before stopping the group and reporting an unknown outcome. Detached processes that leave the group are outside this protection. It supplies no proof of VM teardown. The direct ChatGPT route uses no CLI subprocess.

The [Linux debug-build test](../evidence/development/adapter-shutdown.json) uses a temporary synthetic CLI with a second process holding a lock and both output pipes. Both cancellation and early parent exit released the lock, retained one unresolved effect and prevented another request. Run `python3 scripts/check_adapter_shutdown.py PATH_TO_BH --out FILE` to repeat it. This test does not cover termination initiated by a separate Codex app server supervising NymCode as an MCP child.

## Parallel ranking for large directories

The first 512 directory entries use one thread. Longer listings can use up to two additional threads, each with a 256 KiB stack, one 64-entry batch and its own top 1 to 50 timestamps and task IDs. Failed thread creation leaves the work with the caller. A metadata error or cancellation stops the listing. All selected rows still require a valid journal. Unrelated sessions never share a state cache or index.

A [second paired Linux run](../evidence/development/history-workers.json) measured 10,000 synthetic journals and 100 launches per arm after one warmup. The previous single-threaded build needed 46.73 ms at p50 and 90.31 ms at p95. Bounded ranking used 36.76 ms and 70.56 ms. The 50 ms tail target remains open. Compare within a run because the same single-threaded build differed substantially across trials. These measurements cover a warm directory on this shared machine. Additional work on busy hosts, memory and CPU use, macOS and cold disks remains.

## Intervention records

A rejected action, stale or ambiguous edit, repeated lookup, repeated request for an unchanged check, or a second edit with the same failure can trigger a record. The first trigger for each class consumes its one opportunity in this task. A record contains the decision number, private revision, reason code and disposition. Raw requests and failed preimages are excluded. The agent stops on two consecutive decisions with no new evidence. An unchanged failure compares the frozen contract, failure list, distinguishing example and skips while excluding candidate identity.

A guided hint is a constant inserted only if the next request already needs to be prepared, follows immediately on the same revision and has room. NymCode drops the hint before dropping any additional task observations. Its exact byte count covers one field in the inner JSON context including its comma. Subsequent transport escaping, remote tokenizer behavior, admission failures and any price effect are separate. An included hint establishes preparation only. Actual provider dispatch and usage still come from the request ledger. No intervention ever causes another dispatch. The default reports uncalibrated triggers without adding model text. The setting affects future requests only and never modifies prior records.

## Optional CLI response boundary

The live adapter drains stdout into one line buffer at a time, with limits of 96 KiB per frame, 256 KiB total, 512 events and 128 distinct item IDs. Version and account probes retain their smaller plain-text limits. The stdout decoder drops completed reasoning text, checks item and turn identities and accepts standalone completed items as well as complete start/update/end sequences. Only one final message can supply an action. A failed turn must also be the last record and have a matching failed exit. An exit signal, unacknowledged stream, contradictory event or trailing byte leaves the operation unresolved. The decoder consumes the rest of the pipe without retaining it and records the first discarded byte and original length.

Usage is recorded after an unambiguous success and before validating the proposed action. A complete, chargeable reply with the wrong action schema can receive the normal correction. Stderr cannot confirm subscription usage or establish a verdict.

The [paired offline check](../evidence/development/cli-ack.json) runs a synthetic executable against two controller builds. The older binary answered after an update without a start, an unfinished item and a reused item ID with a different type. It also accepted three inconsistent failure acknowledgements. The new binary held all six, dispatched no second request and recorded no confirmed turn. These checks cover the optional CLI only. They establish no remote protocol or invoice behavior. Repeat with `python3 scripts/check_ack.py NEW_BINARY --control PRIOR_BINARY --out FILE`.

## Repeated large reads on Linux

The [raw terminal samples](../evidence/development/churn.jsonl) cover a release build of `7147246` on Linux x86-64. Each plain terminal requested a 12 KiB page of a 4 MiB UTF-8 source. NymCode reread and revalidated the full file each time. The driver verified the exposed bytes, source identity and absence of local writes. After five warmups, it measured 100 more rounds and sampled each waiting controller at every prompt.

| Independent terminals | Total warm PSS | Total final PSS | Maximum growth per process | Extra descriptors at prompts | Median to last prompt | p95 to last prompt |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3,212 KiB | 3,284 KiB | 72 KiB | 0 | 28.74 ms | 41.78 ms |
| 10 | 4,586 KiB | 5,306 KiB | 72 KiB | 0 | 171.02 ms | 244.23 ms |

Anonymous PSS rose and fell during the trial. It returned to the starting level on rounds 37, 61 and 85 in the single-controller run. The file-backed code pages were shared across simultaneous controllers. No helper was present at sample time. Approximate individual RSS high-water marks came from Linux VmHWM. The driver and kernel PTY buffers are outside controller PSS. The ambient counters include unrelated work. There was no provider or guest. Additional evidence is required for long sessions, dedicated workload isolation and a 48-hour soak.

### Sustained reads on ten terminals

On 24–25 December 2026, [180 rounds over 15 hours](../evidence/development/retention-15h.jsonl) completed on Linux x86-64. Ten independent terminals each requested one 12 KiB page of a 1 MiB file every five minutes. Each read revalidated the file. Five warm-up rounds preceded the measured 1,800 reads. The binary contains the checker source identity from `3928f2c`. The acquisition script matches `dcd3973`.

| Combined warm PSS | Largest sampled PSS total at a prompt | Final total | Largest rise in one controller | Longest return across ten prompts, p50 / p95 |
| ---: | ---: | ---: | ---: | ---: |
| 5,054 KiB | 5,090 KiB | 4,758 KiB | 4 KiB | 49.21 / 206.64 ms |

No sampled prompt showed additional descriptors, threads or proportional swap. The largest approximate individual RSS high-water mark was 4,304 KiB. These are shared-host observations at rest. A compiler and other workloads shared the machine. PSS can decrease as shared pages acquire more readers or pages are evicted. The 15-hour run leaves the 48-hour gate open.

Audit the stored sample with `python3 -EsB scripts/check_churn.py evidence/development/retention-15h.jsonl`. Add `--binary PATH` to require the original executable digest.

A [separate 18-hour continuation run](../evidence/development/retention-pages-18h.jsonl) completed on 25 December 2026. Ten controllers used the Rust release build from `c015f2c` and the driver from `714de20`. Every five minutes each terminal read the opening 12 KiB and requested the next two pages of a 4 MiB file. The driver checked the exact page contents, offsets, freshness markers and stable replies. All 216 rounds finished, covering 6,480 pages after warm-up.

| Combined warm PSS | Largest sampled PSS total at a prompt | Final total | Largest increase in one controller | Time to the last of 30 replies, p50 / p95 |
| ---: | ---: | ---: | ---: | ---: |
| 5,037 KiB | 5,528 KiB | 4,218 KiB | 50 KiB | 300.79 / 941.56 ms |

No additional threads, descriptors or proportional swap appeared at a sampled prompt. The largest individual approximate RSS high-water mark was 4,084 KiB. This measures controllers on a shared Linux x86-64 host with no inference or guest. The duration leaves the 48-hour retention target untested. Different workloads prevent a direct latency comparison with the 15-hour run.

Audit the raw log with `python3 -EsB scripts/check_churn.py evidence/development/retention-pages-18h.jsonl`.

In [100 fresh interactive starts](../evidence/development/editor-framed.json), prompt readiness was 2.252 ms at p50 and 4.740 ms at p95. A single editor key took 0.129 ms and 1.539 ms respectively. The separate [500 MiB exercise](../evidence/development/streams-framed.json) measured a p95 of 0.410 ms for 100 cooked terminal echoes during a live task. Controller PSS at those echoes ranged from 3,836 to 3,856 KiB. Concurrent oversized stdout and stderr left the required result unresolved.

Repeat on a quiet Linux host with a static release build. Reserve a fresh output name for each run.

```sh
python3 scripts/bench_churn.py ./nymcode --out reads.jsonl
# 48 hours, ten live controllers reading every five minutes
python3 scripts/bench_churn.py ./nymcode --interval-ms 300000 --cycles 576 --out soak.jsonl
python3 scripts/check_chat.py ./nymcode --samples 100 --out editor.json
python3 scripts/check_duplex11.py ./nymcode --mib 500 --samples 100 --out stream.json
```

Use `python3 scripts/check_churn.py soak.jsonl --binary ./nymcode` to verify the executable digest, source generator, interval, sample count, peak, final changes and timing summary without launching any processes. Add `--progress` to read a still-growing paced run. A complete prefix without the final summary reports `complete: false` and exit 5. This checks internal consistency of the capture. The final post-loop sample is represented by aggregate deltas. The reader cannot establish independent provenance or reconstruct counters between prompts.

### Linux history ranking

The [session discovery study](../evidence/development/terminal/session-window/README.md) compares one project-scoped page with task review and reopening. Two alternative Linux directory readers stayed experimental after [3,000 matched command pairs](../evidence/development/terminal/session-window/reader.md).

The Linux reader examines fixed-size lowercase task IDs with a bounded directory buffer. It requests file type and mtime relative to the open state directory with no symlink following. Worker queues hold at most 64 names and a top page each. Incomplete or unsupported statx data returns to the portable path with a fresh directory cursor. Ranking never decides whether a receipt is valid. NymCode still replays each displayed journal, including a damaged or pending one. In-place changes to any journal can affect rank even when the directory timestamp stays the same.

Two paired Linux x86-64 runs with a fresh set of 10,000 short journals each compared the release build at `6689c64` with the bounded Linux reader. Each arm used one warmup and 100 new processes per set. The timer covers the first ten historical results through process exit. Every page agreed with independent timestamps. Insertion, truncation, restoration, in-place reranking, equal timestamps and deletion were checked separately.

| Sample | Portable p50 / p95 | Linux reader p50 / p95 |
| --- | ---: | ---: |
| [First](../evidence/development/history-names.json) | 32.78 / 42.33 ms | 26.39 / 34.77 ms |
| [Repeat](../evidence/development/history-names-repeat.json) | 33.74 / 42.24 ms | 25.90 / 35.91 ms |

Both arms met the 50 ms p95 target under these conditions. Older samples on this host exceeded that threshold. This result covers a warm synthetic directory on this Linux host. It leaves cold storage, higher load, other operating systems and long-history recovery unqualified.

## Journal replay memory

The [paired recovery trials](../evidence/development/replay/README.md) cover two changes to the Rust reader. One validator handles history, recovery, retention and delivery. It decodes the prepared receipt directly into its typed fields. The record must be an object with a single event tag. Historical replay never authorizes new work.

Review, recovery, revision selection, journal delivery, retention and Bedrock budget recovery share a bounded frame reader. A read pins and locks its file. A writer validates through its existing locked handle. Both paths check the directory entry, file identity, size, metadata and final EOF again. Retention computes the same full removal digest while replaying and checks every byte again under the maintenance lease before removing the task.

The writer limits each journal to 4 MiB. The number of records depends on their encoded size. Before a model decision, NymCode checks for space for the final receipt and settlement records. On long tasks, it also measures the encoded receipt every 16 decisions starting at decision 32. Above 640 KiB it stops before another call to leave space in the 768 KiB frame. Sampling does not guarantee that every oversized result will fit. The writer checks the exact limit on every record. It reserves the 44-byte header and four-byte checksum, then restricts the serializer to the smaller of 768 KiB and the remaining body allowance. Escaped bytes count at their final JSON size. If a record cannot fit, serialization stops before the file, sequence number or previous digest changes. A later filesystem write failure can still leave a torn frame. Recovery withholds any unconfirmed delivery.

After reading the final complete record, the reader may reuse its input window to compute the delivery digest. If any bytes remain, including a truncated tail, it keeps the window and checks those bytes separately.

The reader starts with at most 16 KiB and grows to fit the largest encoded frame, capped at 768 KiB plus 48 bytes. A 4 MiB journal can pass through the same allocation. This bound covers the input window only. Decoded receipts, the reducer, display, temporary JSON allocations, executable pages and other runtime state have separate costs. A torn last frame cannot establish delivery. An unexpected short read before the recorded EOF is an integrity failure.

### Linux measurements

The following measurements compare release builds of `40e256e` and the sliding window reader with the checkpoint feature. Each pair runs both complete `nymcode recover` commands in balanced randomized order on the same warm synthetic journal. One fixture is a single cited read. The other is a private, unverified proposal with eight revisions and long quoted context lines. Both journals come from the ordinary attached session path. The test requires equal historical events and rejects a bad CRC, a wrong sequence, a changed previous-frame link and two interrupted deliveries for each program and case.

| Task and sample | Time p50 / p95, whole file | Time p50 / p95, sliding window | Median peak RSS, whole file → window |
| --- | ---: | ---: | ---: |
| [Read, CPU 2, 100 pairs](../evidence/development/journal-100.json) | 3.19 / 5.20 ms | 3.42 / 5.10 ms | 4,080 → 4,196 KiB |
| [Read, CPU 3, 200 pairs](../evidence/development/journal-repeat.json) | 3.13 / 5.08 ms | 2.96 / 4.87 ms | 4,080 → 4,196 KiB |
| Eight edits, CPU 2, 100 pairs | 27.29 / 50.95 ms | 25.54 / 36.67 ms | 6,760 → 4,716 KiB |
| Eight edits, CPU 3, 200 pairs | 24.33 / 36.18 ms | 22.79 / 31.61 ms | 6,760 → 4,716 KiB |

The 2.27 MiB journal used 30% less median peak RSS on both runs. The 7.7 KiB journal used 116 KiB more, with inconsistent median latency movement. Peak RSS includes resident executable and runtime pages. The small result cannot be attributed to a particular allocation from this counter. These commands cover historical task recovery on one Linux x86-64 machine. They exclude model time and human review.

```sh
python3 scripts/bench_journal.py ./nymcode --control ./nymcode-40e256e --cpu 2 --cycles 100 --out /tmp/recovery.json
```

The fixture compiles a small C++23 launcher with `g++`. The launcher times from fork to wait and reads the child's Linux `wait4` counters. Forking from the same small image avoids carrying a large Python driver's pre-exec high-water mark into these samples. The launcher is only used for benchmarking. NymCode has no runtime dependency on it.

## Interactive prompt on a long draft

On 25 December 2026 the Linux x86-64 checkpoint builds at `239078c` and `a4f0f92` handled the same 3,305-byte, 61-line draft. [bench_editor.py](../scripts/bench_editor.py) sent one key at a time through each open 90 × 24 pseudoterminal, measured from write through the last expected output byte, and reconstructed all six visible rows and the cursor after every key. After one warm-up pair, each of 300 pairs used randomized arm order. All keys left the two displays in agreement.

| Key | Earlier bytes | Updated bytes | Earlier p50 / p95, ms | Updated p50 / p95, ms |
| --- | ---: | ---: | ---: | ---: |
| Append | 353 | 1 | 0.412 / 2.228 | 0.082 / 1.350 |
| Left | 353 | 3 | 0.476 / 2.515 | 0.068 / 1.268 |
| Right | 353 | 3 | 0.397 / 2.083 | 0.066 / 0.878 |
| Erase | 352 | 6 | 0.439 / 2.365 | 0.067 / 0.561 |

[Raw pairs](../evidence/development/editor-delta.jsonl) include binary and driver hashes, machine pressure, all key latencies and byte counts. Total output was 423,300 and 3,900 bytes. The editor keeps six rows, uses the ordinary layout for wrapping, pasted text and complex cursor movement, and emits only the required terminal instructions on simple edits. A Rust test compares both paths across 16,384 mixed edits.

A [second run](../evidence/development/editor-move.jsonl) compared the intermediate `59ec5fd` to `a4f0f92`. Incremental rendering alone took 30 bytes per sequence. Avoiding layout for simple movements and erasure reduced this to 13. Even the common append path varied across arms and runs. Scheduling, CPU placement and the PTY reader contribute to timing. The byte count is more repeatable than the speed ratio.

[100 fresh processes](../evidence/development/editor-start.json) of `a4f0f92` with warm files reached the first prompt marker in 1.736 / 3.697 ms and echoed the first character in 0.358 / 2.652 ms (p50 / p95). These checks used [check_chat.py](../scripts/check_chat.py) on an idle terminal. Both experiments ran on a shared Xeon Platinum 8573C with a four-core cgroup quota. They exclude remote transport, physical display latency, model work and output floods.

```sh
python3 scripts/bench_editor.py ./updated/nymcode --control ./previous/nymcode --cycles 300 --out editor.jsonl
python3 scripts/check_chat.py ./updated/nymcode --samples 100 --out startup.json
```

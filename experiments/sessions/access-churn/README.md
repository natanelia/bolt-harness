# Can one chat change permissions repeatedly?

A Linux-only exercise for the frozen Bolt **5.0.0-alpha.11** x86-64 musl binary.
The developer works across two folders in Sandboxed, asks about the private
draft, narrows access to Read only, then returns to Sandboxed. We check what
the **next requests** actually contain and how one long-running controller
uses memory. This is a synthetic, local session with no inference or billing.
The experiment lives outside the archived release suite.

## What happened on 28 December 2026

**All 100 measured cycles passed.** Both originals remained unchanged.
The follow-up read both current draft values, Read only dropped the private
markers, and Sandboxed reopened both originals after each regrant. The same
local cache namespace and static request envelope survived. These checks
cover the projected requests and attached draft. They do not delete local
task history, test a real model cache or establish OS-wide isolation.

The one session produced 105 partial private drafts, 315 answered questions
and one cancellation, including warm-ups. All **421 receipts** reconciled
with 1,261 authenticated scripted requests and the ordered checkpoint
across 36 pages. The stop control closed the socket after 43.0 ms and
restored the editor after 51.8 ms. These are single observations.

| Controller or state | After warm-up | After 100 more cycles | Change | Maximum at a measured boundary |
|---|---:|---:|---:|---:|
| PSS in KiB | 1,450 | 1,677 | +227 | 2,052 |
| Anonymous PSS in KiB | 232 | 340 | +108 | 384 |
| RSS in KiB | 6,356 | 6,464 | +108 | 6,508 |
| File descriptors | 4 | 4 | 0 | 4 |
| Threads | 3 | 3 | 0 | 3 |
| State files | 22 | 422 | +400 | 422 |
| Logical state bytes | 335,600 | 7,049,427 | +6,713,827 | 7,049,427 |
| Allocated file bytes | 376,832 | 7,770,112 | +7,393,280 | 7,770,112 |

The approximate process resident high-water mark was 6,632 KiB. File-backed
PSS can change with page sharing. The observed increase alone cannot
separate allocation retention from shared-page accounting or establish a
leak rate. Disk growth includes the task journals retained for review.

### Timing under shared CPU load

Linux 6.18.64 x86-64 on Intel Xeon Platinum 8573C, Python 3.12.14, CPU 4,
nice 10, shared four-core cgroup quota and 16 GiB cgroup memory limit. The
one-minute system load rose from 4.992 to 8.064. Cumulative shared cgroup
CPU throttling grew by 4.286 seconds. Linux pressure counters were unavailable.
This run checks correctness and working-set growth. Use these timings only
as observations from this loaded host.

| Input to complete editor frame | Wall p50 ms | Wall p95 ms | Controller CPU p50 ms | Controller CPU p95 ms |
|---|---:|---:|---:|---:|
| Edit | 88.9 | 320.9 | 25.6 | 83.0 |
| Follow-up | 93.8 | 310.7 | 24.5 | 70.8 |
| Narrow | 43.8 | 193.3 | 11.0 | 43.5 |
| Return | 74.1 | 355.6 | 19.5 | 85.4 |
| Sum per cycle | 319.7 | 1,224.5 | 87.6 | 243.2 |

Replay [the anonymous capture](run.jsonl) from the repository root without
a binary, socket, project or model.

```sh
python3 -ISB experiments/sessions/access-churn/run.py --replay experiments/sessions/access-churn/run.jsonl
```

The full file SHA-256 is
`1ab07366a2ece3fec7fe8d46948bd1ab57cf78ab02c7b6820599c2144520dc41`.
The summary's internal digest covers the preceding records only.

## Protocol fixed before measurement

- Use one new 114 × 28 PTY, one continuously running controller, one new
  checkpointed session and two generated single-line Python files in a private
  temporary directory. The child has an empty executable search path, an
  isolated home and a one-run random local test secret. No source execution,
  guest, host command, real credentials, TCP service or external project.
- Use the existing Linux Unix-socket authentication and the controller's
  local prefix protocol. Verify PID, model, generation limit, session-scoped
  namespace, static prompt and response schema on every dispatch. The peer
  scripts 100 input and four output tokens per completed request, with zero
  cached on the first and 75 on subsequent ones. These artificial counters
  test accounting. They cannot measure successful reuse, savings or quality.
- Run five full warm-ups and **100 consecutive measured cycles** on the
  same chat without reconnects, discarded outliers, retries or clearing
  history. Keep warm-ups in the raw file. Each cycle uses these four turns.

| Turn | Developer action | Required observation |
|---|---|---|
| Edit | In Sandboxed, edit one project and one sibling file | Both originals opened, two exact replacements in one private revision, matching diff on review, partial outcome with exit 5 |
| Follow-up | Ask about both files in that draft | Both read-only private copies freshly opened, current cycle's values, citations and matching parent receipt, answered with exit 0 |
| Narrow | Choose Read only, ask about the project | No old private transcript, sibling or draft markers in either request, project-only permissions and original project bytes, answered with exit 0 |
| Return | Choose Sandboxed, ask about both folders | Empty private inventory at start, no prior draft pointer, both disk values freshly read, answered with exit 0 |

- Check the footer across each permission change and validate every new
  receipt via a separate local replay. Check both original files and folder
  entries after every turn. For the last control, start one more request,
  withhold the reply, type `/stop`, require EOF at the peer, an editable
  composer, a cancelled receipt and normal terminal restoration. Audit the
  entire session in order after exit. Any mismatch fails the run. A short
  smoke test is for calibration only.
- Measure each turn from writing the input to receiving the complete editor
  frame containing the expected result, using one monotonic host clock.
  Include scripted transport, durability and terminal work. Sample the
  controller process CPU clock around each turn. Permission prompts,
  independent receipt replay, review and observer sampling are outside these
  intervals. Report per-turn distributions and sums of the four intervals.
  These sums omit developer think time and permission interactions. Use
  nearest-rank p50 and p95 over 100 cycles, plus extrema. The stop is a single
  observation outside those distributions.
- Sample the waiting controller after each cycle via Linux smaps_rollup,
  status, fd and task children. Report PSS, RSS, approximate VmHWM, FD and
  thread counts separately from logical bytes, allocated file blocks and
  file counts in the durable state directory. Growth uses the fifth warm-up
  as baseline. Observe pressure and machine constraints at the endpoints.
  The sampled PSS peak can miss transients. The peer, driver, separate replay
  process and shared system workload are excluded from controller counters.
  Disk totals exclude directory metadata and filesystem overhead.
- Keep only bounded, anonymous measurements, aggregate verdicts, identities
  of the binary and measurement code, and a static envelope digest. Never
  export prompts, file contents, private IDs, session paths, credentials,
  cache keys, process IDs or raw journals. Offline replay checks capture
  consistency, ordering, sizes, code identity and statistics. The live run
  alone can inspect the transient requests and exact private receipts.
  A local digest detects accidental corruption and provides no attestation.

## Reproduce

From the repository root, use Python 3.11 or later. The tests and replay use
only local Python code. For a fresh run, supply an independently obtained
x86-64 musl executable with SHA-256
`4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe`.
The driver verifies this digest before and after launching the binary. The
machine needs Linux procfs access to its own children, finite cgroup v2 CPU
and memory limits, a usable CPU 4, PTYs and local Unix sockets. The harness,
terminal, peer and replays all inherit CPU 4 and nice 10. The driver refuses
to overwrite an existing output file.

```sh
DIR=experiments/sessions/access-churn
python3 -ISB "$DIR/test_study.py"
python3 -ISB "$DIR/run.py" --replay "$DIR/run.jsonl"
# Set BH to the pinned executable's absolute path before the next two commands.
taskset -c 4 nice -n 10 python3 -ISB "$DIR/run.py" --smoke "$BH"
OUT=$(mktemp -d)
taskset -c 4 nice -n 10 python3 -ISB "$DIR/run.py" --capture "$BH" --out "$OUT/run.jsonl"
```

The pilot fixed the expected SHA-256 of the static instructions and response
schema at `44ce87a021af7446a18833c81e05e8bf5d9963242618b83005a37521ec1f3b26`.
This uses the existing sandbox check's JSON encoding of the pair. The
controller's projection, request-body and response-body byte counters must
also match independent byte counts from the synthetic peer. Authorization
still changes the dynamic request. The test checks each new request and
cannot establish that another provider erased earlier context.

The private temporary data is removed on normal completion. The capture
contains one header, 105 cycles, a teardown record and a recomputed summary.
The first record binds the Python drivers by repository-relative path and
digest. Columns named `Pss*`, `SwapPss`, `Rss` and `approx_hwm_kib` use
KiB. Durations use ns. Prompt byte counts cover all requests in the turn.
Ambient CPU, memory and I/O pressure values are Linux `some avg10` in basis
points or null when unavailable. Cgroup memory uses bytes, CPU quota uses
millicores, throttling uses cumulative microseconds and load is one-minute
load multiplied by 1,000. These shared workload figures show context only.

## Calibration and exclusions

The first short pilot checked cursor visibility using a picker-specific
assertion on Ctrl+C. The driver now checks the restored draft, a fresh key,
a successful clear and terminal restoration on exit. An initial full-length
attempt completed all individual receipt checks, then the short-session
audit helper rejected the final summary. The CLI returns 12 entries per
page even when it audits every journal. We retained no measurements from
that attempt. The revised audit requires an all-journals replay once, then
compares all pages with the exact turn IDs observed live and confirms zero
restored grants or replayed effects. A three-cycle control covers 13 turns
including cancellation, crossing that page boundary. The recorded study
starts again from an empty temporary directory.

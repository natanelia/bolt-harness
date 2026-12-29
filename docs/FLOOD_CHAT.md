# Chat interaction under terminal pressure

This Linux experiment checks whether a developer can type into NymCode's actual chat editor, get an answer, cancel a pending task and resume editing while another writer saturates the **same terminal**. It exercises one persistent `nymcode chat` running against the local fixture. No model, network service, sign-in, downloaded project, shell tool or paid account is involved.

The pressure source matters. A separate writer sends numbered redraws directly to the PTY slave. NymCode contends for terminal output but never ingests this flood. [Repeated stream pressure](../scripts/repeated_flood.py) covers NymCode draining a provider pipe, and [chat flow](../scripts/check_chat_flow.py) covers cancellation with a paused terminal. While a task is running, chat uses canonical terminal input for `/stop`. A character echoed by the kernel at that point cannot establish editor responsiveness. Both typing measurements here require NymCode's raw editor with kernel echo disabled. Neither measures typing a new draft during an active request.

The [alpha.10 capture and results](../evidence/alpha10/interactive/README.md#typing-under-output-pressure) cover one warm-up and 100 successful trials. Both raw editor probes were below 50 ms throughout. A separate incomplete attempt with the first protocol remains available for diagnosis.

## Reproduce

Use a trusted release build, Linux with procfs and standard PTY flow control, and Python 3.11 or newer. Set `NYMCODE` to the executable and `PRIVATE` to an existing private directory outside the project. Capture files must be new. Run from the repository root, preserving the revision of the driver and fixture.

```sh
python3 -EsB -m unittest discover -s scripts -p 'test_flood_chat.py'
python3 -IB scripts/bench_flood_chat.py --binary "$NYMCODE" --smoke --out "$PRIVATE/smoke.jsonl"
python3 -IB scripts/bench_flood_chat.py --smoke --audit "$PRIVATE/smoke.jsonl"
```

The smoke run uses two measured 32 MiB trials after one identical warm-up. Its purpose is to detect setup or protocol problems. The unit tests use simulated timestamps and include a simulated 100-trial replay.

For the [interaction study](PRD.md), use the default profile. Plan for **49.3 GiB of PTY traffic** across 101 floods. Only summaries, timestamps, byte counts and bounded evidence fields go to disk in the capture. There is no flood-sized file. Avoid competing builds and keep any failed or interrupted attempts alongside the completed data.

```sh
python3 -IB scripts/bench_flood_chat.py --binary "$NYMCODE" --out "$PRIVATE/chat-flood.jsonl"
python3 -IB scripts/bench_flood_chat.py --binary "$NYMCODE" --audit "$PRIVATE/chat-flood.jsonl"
```

Replay starts no processes. Supplying `--binary` to `--audit` additionally checks the release digest. For later replay use the matching source revision. The driver checks its recorded script digests even when the executable is unavailable. A smoke capture cannot satisfy a full replay.

## Why use 2 KiB redraws?

The [first alpha.10 recording](../evidence/development/terminal/alpha10-incomplete.jsonl) stopped at a redraw mismatch in measured round 29. Version 1 wrote 16 KiB at a time. The failed bytes were discarded, so the precise cause of that failure is unknown.

A [Linux PTY control](../scripts/probe_pty_echo.py) reproduces the failure class without any NymCode process. It pauses output, starts one numbered write, edits a queued character into `/stop` and resumes output. It checks the edited line on the slave and the exact echoed bytes and frame on the master. On [this machine](../evidence/development/terminal/pty-echo.json) one of 2,048 large writes contained the entire kernel echo at byte 2,048. All 2,048 smaller writes remained contiguous. The diagnostic uses shorter quiet periods than the chat trial. Run it on Linux with `taskset -c 4 python3 -IB scripts/probe_pty_echo.py` or choose an available CPU.

Version 2 uses 2 KiB writes and checks a further 1 ms of silence before attempting the blocked write. It takes a half-frame read to start a probe while output is in progress. Small writes have no assumed atomicity. A single interleaved byte still fails the chat trial. The total byte count stays fixed. The larger number of writes changes the workload, so keep the two series separate.

## What happens in a trial

1. One 90×24 PTY, chat process and local Unix-socket fixture persist through an excluded warm-up and 100 measured trials. The fixture uses a fresh ephemeral shared key and an isolated home. It exposes one generated read-only TypeScript source file to NymCode. Temporary state and task journals are removed on exit.
2. Each trial streams exactly 500 MiB in 256,000 numbered 2 KiB frames. Each frame saves the cursor, redraws the first line and restores the cursor. The byte count includes terminal controls. The reader checks every frame in sequence, rejects damage and split UTF-8 or cursor sequences, and records one monotonic timestamp per completed MiB. There is no terminal emulator or physical display in this experiment.
3. After the first eighth of the flood, the driver starts a key press during a partially received frame. It verifies the rendered glyph and cursor position and clears the draft. At one quarter, a submitted question causes a source inspection followed by a short, cited answer. The driver checks the exact answer on the PTY and the source span in the receipt.
4. At halfway, a second submitted question reaches a fixture that withholds its answer. After a frame boundary the driver sends XOFF, checks for silence, attempts another redraw and verifies 25 ms of silence even with an echo pending. It clears the pending character and submits `/stop`. The peer must detect disconnection while output is still paused. After a further 25 ms quiet period, XON resumes output. NymCode must return the cancelled task's editable draft. A second raw key appends to that draft while the flood is still active. Ctrl+C then clears it.
5. Each trial must finish the entire flood, settle and pass two independent `nymcode explain` checks. The receipts must show the expected source revision, an answered request with its citation and a cancelled request with exit 130, no edits, no unresolved effects and no external provider calls. The source must remain unchanged. Missing evidence stops capture. Failures are never retried inside the driver.

## Reading the evidence

All intervals use one host's monotonic clock. The full result gives nearest-rank p50, p95, maximum and sample count for **100 warm observations on the same controller**. These are correlated observations. The single initial `first_prompt_ns` measurement does not estimate a startup percentile.

| Field | Start and end |
| --- | --- |
| `key_to_echo` | Before writing one key through the PTY master to receiving NymCode's complete cursor placement for the first edit |
| `restored_edit` | Before appending a key to the restored draft to receiving the appended glyph |
| `send_to_answer` | Just before the local peer sends the answer frame to receiving the full short answer at the PTY master |
| `submit_to_answer` | Submission through source inspection, second fixture decision and the complete answer |
| `stop_to_disconnect` | Submission of `/stop` to the peer observing socket closure, including its polling delay |
| `resume_to_draft` | XON to receipt of the restored draft's cursor placement |
| `slowest_mib` | Largest gap between completed MiB markers, starting at trial creation, subtracting only the overlap with deliberate XOFF |
| `paused`, `blocked_write`, `flood` | XOFF to XON, attempted redraw to write return, and total time through the final pressure frame, respectively |

The short answer timing is a conservative bound for this fixture. It includes local transport, parsing, output and driver scheduling. It cannot isolate first received model text to render, provider latency or screen paint. A bound over 30 ms leaves the narrower render target unresolved. The progress check `minimum_interleaved_frames` counts completed frame boundaries observed from each key to its echo and from question submission to the answer. Every such interval must cross at least one. Some bytes may already be buffered when a key is sent.

Process values are in KiB. The controller is sampled while the second request is pending and after each flood and quiet period. `retained_delta` compares final idle counters to the idle warm-up. `max_hwm_kib` uses Linux's approximate VmHWM. Peer and driver PSS are sampled separately. Ambient cgroup values include other work and are never added to process PSS. This workload cannot establish a whole-workload peak or replace the [large-read retention check](../scripts/bench_churn.py).

Read `flags` even after a successful replay. The driver calls out p95 values reaching 50 ms for either edit, 30 ms for the answer bound and 500 ms for either cancellation or recovery. A single 500 ms gap in unpaused MiB progress is flagged. The latter 500 ms limits are diagnostic thresholds. It also flags active PSS over 32 MiB, idle PSS over 8 MiB, retained PSS growth of at least 2 MiB or descriptor growth. A flag preserves the measurements for investigation.

JSONL has an identity and control record, one record per attempt including warm-up, and a terminal summary. Replay recomputes intervals, coverage, receipt expectations, task uniqueness, memory changes, flags and the digest of preceding records. Truncation, extra rows, duplicated fields, missing markers and modified evidence fail replay. This checks internal consistency and ordinary corruption. Raw terminal output and key material are discarded, so replay relies on the capture driver's live wire checks and provides no independent proof of authorship.

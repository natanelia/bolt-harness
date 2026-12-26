# A real local decision loop

This exercise sends **generated TypeScript only** to an explicitly selected CPU model. No ChatGPT, Bedrock, Codex CLI, metered inference or remote grading is involved. The GGUF, compiler and inference runtime are separate lab inputs. The Bolt controller is the static Linux x86-64 checkpoint build at `bf24b63`.

## What counts

A two-line file declares a color and an unrelated fallback. Each run gets an independent private state directory. The question needs the exact value `Grey` plus a citation covering the definition. The repair needs one exact `Grey` → `Gray` patch, all three frozen text checks and the unchanged checkout. The grader reads the patch back from `bh explain`. No project code runs. A pass on a simple text contract alone does not establish the requested edit.

The [fixture](fixture.jsonl) deliberately returns a relevant citation with an uninformative answer. Both answers miss the independent grade. Both fixture edits pass. The [fixture interruptions](fixture-stop.json) exercise the observer with a finite artificial delay. Exclude fixture numbers from performance estimates.

## First observations

[Unmodified presentation](standard.jsonl) with `--focus label.ts`. The model already had the complete, cited source. It chose `discover` and then a blocked `inspect` on **both** tasks. No private edit or answer was accepted. Every task and decision is included. The trace records the blocked operation. It omits its arguments.

| Task | Outcome | Wall seconds | Seconds waiting on model calls | Input / output tokens | Controller peak sampled PSS |
| --- | --- | ---: | ---: | ---: | ---: |
| Question | Blocked | 91.473 | 91.436 | 1,434 / 82 | 4,604 KiB |
| Repair | Blocked | 138.031 | 137.959 | 2,396 / 67 | 4,736 KiB |

The peer took 11.666 seconds to start separately. This includes the reference peer's model digest check, imports and initialization. The driver also checks the GGUF and executable outside the measured intervals. The largest reported peer VmHWM was 2,407,828 KiB. Linux VmHWM is an estimate for the whole Python model process, including file-backed mappings. It is distinct from controller PSS and the 4 GiB peer address-space ceiling. Local inference has no metered API charge here. Hardware cost is unknown. With zero exact answers or patches the cost and time **per success** are undefined.

## Setup and replay

- Linux x86-64 on a shared Intel Xeon Platinum 8573C host, four CPU equivalents and 16 GiB cgroup limit. Two computation threads, one OpenBLAS thread, CPU inference, temperature zero, 16,384-token context and up to 4,096 generated tokens. Each task permits four decisions and each repair two edits.
- [Qwen2.5-Coder-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/f86cb2c1fa58255f8052cc32aeede1b7482d4361/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf), 1,117,320,768 bytes. SHA-256 `cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046`.
- Python 3.12.14 and `llama-cpp-python==0.3.19`. PyPI source SHA-256 `6816e4a0a74ae9a356e7a0546e13147543f01f695c86a28d940e4b86519acf13`. GCC 14, CMake 3.31.10, `-DGGML_NATIVE=ON -DGGML_OPENMP=ON -DGGML_CUDA=OFF`. Locally built wheel SHA-256 `e53fda9642a22437039588b1356ada702e5891ce2d8bf037948e8baf8edf4359`. The wheel depends on this machine's instruction set.

Run the [trial](../../../scripts/bench_peer.py) from the repository root with an already approved model file, trusted interpreter and a new output path. All commands that use the model require a host with sufficient headroom. Audit needs only Python. The capture contains timing, identities and grades. It excludes model text and connection details.

```sh
python3 -EsB scripts/bench_peer.py --audit evidence/development/local/standard.jsonl
python3 -EsB scripts/bench_peer.py --binary "$BH" --python "$PYTHON" \
  --gguf "$GGUF" --sha256 "$EXPECTED_SHA256" --modes focus --out sample.jsonl
```

These are development examples on one host. The cases are exposed and too few for a provider comparison or an estimate of real coding quality.

## Where cancellation time goes

The [observer](../../../scripts/check_local_stop.py) sends SIGINT to Bolt about 50 ms after the first evaluation checkpoint of a focused question. It records the time until it has reaped the controller, then checks when the model process noticed EOF and abandoned the proposal. Both latencies start at SIGINT. The peer stays available for a fresh authenticated health check. The driver checks a cancelled receipt, exit 130, zero edits, no accepted answer, no unresolved effect and an unchanged checkout. It exercises a read-only request, so no guest runs.

With the [original 512-token batch](stop-512.json) the controller returned in 13.3–30.0 ms. The peer noticed the disconnect in 18.42–20.15 seconds. The local runtime cannot interrupt a native evaluation in progress. On this host the largest delay was the first prompt batch.

```sh
python3 -EsB scripts/check_local_stop.py --audit evidence/development/local/stop-512.json
python3 -EsB scripts/check_local_stop.py --binary "$BH" --python "$PYTHON" \
  --gguf "$GGUF" --sha256 "$EXPECTED_SHA256" --count 3 --out stop.json
```

### Batch size

Each size starts a new peer. The first set used the unmodified binding default at `bade482`. The others used the explicit `--batch-tokens` controls at `7285788`, in the order 16, 64, 4, 128, 32. Every signal arrived during the first batch. There are three trials per row. The 18 observations passed the interruption and subsequent handshake checks.

| Prompt batch | Median controller return | Median peer stop | Peer stop range | Peer VmHWM |
| --- | ---: | ---: | ---: | ---: |
| [512](stop-512.json) | 21.31 ms | 19,580 ms | 18,418–20,149 ms | 2,314,308 KiB |
| [128](stop-128.json) | 15.70 ms | 5,511 ms | 5,488–5,919 ms | 2,258,264 KiB |
| [64](stop-64.json) | 13.02 ms | 3,826 ms | 3,006–4,350 ms | 2,248,996 KiB |
| [32](stop-32.json) | 9.17 ms | 2,150 ms | 2,132–2,202 ms | 2,244,748 KiB |
| [16](stop-16.json) | 11.87 ms | 961 ms | 767–971 ms | 2,242,396 KiB |
| [4](stop-4.json) | 15.38 ms | 404 ms | 382–464 ms | 2,240,252 KiB |

The memory figures cover the interrupt exercise only. Smaller batches reduced the observed delay and saved up to 74,056 KiB of peer VmHWM. This measurement says little about a complete prompt, requests during generation or an interrupt arriving near a batch boundary. Follow-up handshakes check readiness without submitting another prompt.

## Changing the first field

The [binding check](grammar.json) compares the exact generated grammar for questions, repairs and repairs that permit removal. In the stock format the name of the first field can commit the decoder to a particular tool. For instance, beginning with `answer` allows only `finish`. With `--operation-first` the decoder has to choose an operation before generating arguments. Nineteen of 22 branches needed a reorder. The remaining three already started with `op`. The [comparison](../../../scripts/check_peer_grammar.py) rejects any other changed rule. This comparison establishes the field order in version 0.3.19 of the binding. The controller still validates the complete action independently.

### The same tasks in the other order

The [operation-first run](operation-first.jsonl) used `--operation-first --modes focus --tasks fix ask`. Each initial request had the same token count and byte length as its control. The binary, local model file, runtime, source, checker, approved paths, budgets, thread count, temperature and 512-token batch limit match. The optional presentation changes the order in which the local grammar generates the JSON fields. The earlier peer inherited the 512-token limit. The new peer sets that limit explicitly. This is a development observation with one attempt per task and presentation.

| Task | Outcome | Wall seconds | Seconds waiting on model calls | Input / output tokens | Controller peak sampled PSS |
| --- | --- | ---: | ---: | ---: | ---: |
| Repair | Exact patch, 3/3 checks | 69.258 | 69.208 | 1,024 / 64 | 4,740 KiB |
| Question | Blocked | 61.328 | 61.289 | 705 / 70 | 4,604 KiB |

The repair reached its first eligible revision after 69.232 seconds. One model call proposed the exact private change. The question again requested a blocked inspection. Both outcomes are retained. Peer startup took 15.097 seconds separately. Its largest reported VmHWM was 2,413,072 KiB. The byte and token counts don't establish prompt equality by themselves. The binding test checks message equality and the [grammar comparison](grammar.json) checks the decoder input.

The exposed repair has a narrow text oracle. There was no independent human review, live subscription, hidden project suite or end-to-end comparison against Codex. Keep the option experimental.

### Interrupted native inference

The optional `--interrupt-eval` experiment attaches the CPU backend's abort callback in `llama-cpp-python==0.3.19`. A closed socket stops the current request. If the callback fired, the peer synchronizes the backend, clears model memory and resets its token count before returning to service. An unavailable reset terminates the peer. Ordinary batch-boundary checks remain active. Use the default path for other versions.

[The plumbing check](fixture-after-fix.json) cancels two requests, authenticates a new connection after each and then requests a different task in the same process. It produced the exact repair and three passing checks. This deterministic fixture uses no model or native callbacks. Its deliberate delay is excluded from speed comparisons.

```sh
python3 -EsB scripts/check_local_stop.py --audit evidence/development/local/fixture-after-fix.json
python3 -EsB scripts/check_local_stop.py --binary ./target/release/bh \
  --fixture --count 2 --after fix --out fixture-after.json
```

In [three real CPU interruptions](stop-native.json), the controller returned after 7.41–16.65 ms. The peer stopped after **63.18–107.08 ms**, with an 83.08 ms median. All three cancellations were observed inside native evaluation, one successful reset was observed per request, and three new handshakes worked. There were no edits from those requests. The same process then made the exact TypeScript correction in one decision and 76.03 s, with 1,024 input tokens, 64 output tokens and all three text checks supported. Its approximate RSS high-water mark rose from 2,256,556 KiB at the end of the interrupts to 2,411,400 KiB after inference.

The earlier 512-token experiment observed a 19.58 s median peer stop. Both exercises used the same controller, model, sample, thread count and memory cap. The later run also used operation-first grammar. They were acquired at different times with shared CPU capacity. The three signals arrived early in the first prompt batch. This is evidence for early CPU interruption and a working follow-up on one binding. It cannot establish a tail bound, a GPU guarantee, equal uninterrupted throughput or erasure of every copy of the input. The [TLA+ model](../../../formal/LocalReset.tla) checks the order of callback detachment, synchronization, memory clearing, reset and reconnect separately.

```sh
python3 -EsB scripts/check_local_stop.py --audit evidence/development/local/stop-native.json
python3 -EsB scripts/check_local_stop.py --binary "$BH" --python "$PYTHON" \
  --gguf "$GGUF" --sha256 "$EXPECTED_SHA256" --operation-first \
  --interrupt-eval --count 3 --after fix --out new-stop-native.json
```

## A cited answer can still miss the question

The small local model received a focused question about the value of the color in a TypeScript declaration. The trial asked whether one example of an answer and its citation would avoid another decision. Both attempts used the same pinned model on the CPU, with operation-first arguments and a 512-token batch. Each attempted one real local inference. Neither met the independent grade.

| Attempt | Controller outcome | Input / output tokens | Wall time | Independent grade |
| --- | --- | ---: | ---: | --- |
| [First implementation](answer-example-a.jsonl) | Blocked | 705 / 70 | 64.830 s | Miss |
| [Corrected prompt boundary](answer-example-b.jsonl) | Answered with a citation | 771 / 19 | 59.838 s | Miss |

The first implementation looked for state after the last line feed. Bolt's state already ended in a line feed, so that attempt omitted the example despite the enabled setting. The second recognized the final JSON line, including its terminator. It cited a valid span without giving the required exact answer. Startup took an additional 15.603 and 15.282 seconds. The two samples have different inputs and a failed intervention. They do not establish a latency effect. No credential, third-party service or billing permission was used.

The optional example and its CLI switch were removed. The corrected trial's code is archived in `d5b3517`. The current fixture recognizes one trailing LF and preserves Unicode line and paragraph separators inside JSON strings.

Use `python3 -EsB scripts/bench_peer.py --audit evidence/development/local/answer-example-b.jsonl` to check the saved result. The grade is independent of the controller's success status.

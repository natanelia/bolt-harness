# Closing a Linux CPU model session

The scripted [combined launcher](../combined/README.md) closed in about 10 ms. Real weights changed the result. The initial 300 ms grace period expired twice in an interactive chat. On the [instrumented failure](failed.json) the generated question had a correct value and citation and the temporary connection disappeared. The supervisor reported status 2 at 316 ms. The earlier setup test also needed a driver change because this kernel lacks the per-task child list. The current driver reads only the dedicated test supervisor's pidfds.

## One native chat per diagnostic

The [first-launch driver](../../../scripts/check_local_welcome.py) opens the installed app, configures a model using a disposable home, checks the saved files, reopens, switches from Sandboxed to Read only, asks for the value of a TypeScript constant and exits. Timings are observed once per build on a shared Linux machine. These are debugging observations. Do not infer p95 or an improvement in generation speed.

| Variation from combined | First answer | Exit including supervisor | Exit status |
| --- | ---: | ---: | ---: |
| [Original 300 ms](failed.json) | 60.86 s | 315.75 ms | 2 |
| [Two seconds for worker exit](grace.json) | 65.10 s | 298.21 ms | 0 |
| [Skip interpreter finalization after the worker returns](fastfresh.json) | 67.93 s | 284.59 ms | 0 |
| [Retain the model until process exit](quitready.json) | 66.03 s | 127.88 ms | 0 |

The last variant keeps the active CPU model in the worker's local variables until the OS unmaps its pages. Only the supervised, offline disposable child uses this route after a normal controller shutdown. The connection and listening scopes have closed, no request remains in progress, and the Rust supervisor owns endpoint removal. Python exit handlers and destructors are skipped on this path. Standalone Python still uses its usual cleanup. Do not generalize this to workers with external writes, output buffers, accelerator resources or unmatched requests.

All four used one full digest read, lazy first activation, one CPU model, alpha.11 controller `4650203` and the same value and citation check. The first attempted build of the third variant reused another variant's Cargo output. The launcher correctly refused to run its mismatched source. The recorded trial used its own new build directory. [Packaging](../../../scripts/package_local.py) now checks the actual embedded bridge and decoder bytes.

## Interrupting an active request

[Four paired interruptions](pilot.jsonl) after one warm-up pair. The terminal had to show a cancellation after an actual Ctrl+C. The driver then submitted `/exit`, waited for the editor, collected the supervisor and checked the worker's pidfd, private directory and original file. All ten sessions left no live worker or temporary connection. The supervisor reported an error in four of four measured runs with regular shutdown and zero of four with retained mappings. Median interrupt to editor was 45.01 and 42.59 ms. Median full close was 325.69 and 310.51 ms. A forced shutdown can still cost time after the grace window as the kernel releases the remaining pages.

The driver starts the interruption 300 ms after the first observed worker RSS of at least 2,240,000 KiB and a completed model read. This bounds the test to a heavy active session. It cannot identify an exact token or CPU instruction. It records only timings, usage counters, identities and exit data. The measurements exclude the explicit user wait before interruption. They cover the synthetic source, pinned 1.12 GB Qwen2.5-Coder-1.5B-Instruct Q4_K_M model and CPU backend used in the [marked-file experiment](../marked/README.md#reproduce). No service, network, GPU or other OS.

## Reproduce

Use the [combined source preparation](../combined/README.md#replay) for each installation. The diagnostics use the name-matched patch in this folder. The baseline for the interruption pilot is the original combined source. The other arm uses `quitready.patch`. Apply with `git apply` in the prepared source root and build each with a **fresh** Cargo target folder and the original locked musl settings. Place the matching `bh-local` and the pinned `bh` next to the integrations folder. No weights are included.

```sh
p=experiments/local/exit
python3 -ISB "$p/test_close.py"
python3 -ISB "$p/close.py" --audit "$p/pilot.jsonl"
taskset -c 0,1 "$PYTHON" -IB scripts/check_local_welcome.py --install "$INSTALL" --gguf "$MODEL" --supervised --infer
taskset -c 2,3 "$PYTHON" -IB "$p/close.py" --before "$COMBINED" --after "$QUITREADY" \
  --gguf "$MODEL" --rounds 4 --capture "$OUT/pilot.jsonl"
```

## Equal allowance plan

Keep the response and grading criteria. Compare the normal and retained-model worker on **100 paired interruptions** plus a warm-up pair. Both get [two seconds](lazyclose.patch) to stop after losing the terminal when an actual model descriptor was selected. The idle and scripted workers keep the short deadline. Apply `lazyclose.patch` to both builds and `quitready.patch` only to the second one. Each build needs its own target folder.

The [pinned runner](equal.py) calls the exact pilot recorder with the two build pins and includes itself in the method check. The primary measure is elapsed time after `/exit` until the supervisor has collected the worker. Compare paired ratios, p50, p95, maximum, unclean returns and missing evidence. Protect time from Ctrl+C to the editor and time from `/exit` until the terminal exits. Include failed terminations. Stop on incomplete observation, lost cancellation, leftover endpoint, host mutation or surviving worker. Long native load, large models and abrupt cancellation are distinct concerns.

```sh
taskset -c 2,3 nice -n 10 "$PYTHON" -IB experiments/local/exit/equal.py \
  --before "$NORMAL" --after "$RETAINED" --gguf "$MODEL" \
  --rounds 100 --capture "$OUT/equal.jsonl"
```

[The first equal-allowance recording](partial.jsonl) stopped after the warm-up and 15 pairs. All 32 recorded sessions had status 0 and removed their endpoints. While measuring the next worker, a file descriptor disappeared between enumerating and reading the process's descriptor information. There is no terminal record for that measurement. Treat this recording as incomplete. Its recorder is in `8b7b438`.

For the independent repeat, the diagnostic can retry the complete descriptor observation up to four times when a numbered entry disappears while the same descriptor directory is present. It still requires both expected pidfds, a matching interpreter, a completed model read and the correct mapping. [Tests](test_equal.py) reject persistent loss, worker exit and unrelated missing files. No chat or cancelled request is retried by that loop.

### Second incomplete observation

The [second recording](missing-prompt.jsonl) stops during pair 90. It has one warm-up pair, 89 complete measured pairs and a final unpaired normal exit. All 181 recorded sessions reported a clean return, a removed directory and a stopped child. During the other session of pair 90, the terminal observer failed to see both the cancellation notice and the restored prompt within four seconds. The recorder omitted the bytes. The reason is unknown. This disqualifies the run from a latency comparison and leaves the retained-model optimization disabled.

[Failure diagnostics](observed.py) now record the size and presence of each terminal marker, tty state and evidence arriving during an additional four seconds **only after the measurement has failed**. The original deadline and failure stand. No repeated command or raw terminal text is involved. [Tests](test_observed.py) include a late complete frame that still cannot pass. To repeat the full comparison under this observer, substitute `observed.py` for `equal.py` on both capture and audit above.

### Complete repeat under CPU load

Keep normal Python cleanup. Retaining the model until process exit shortened background cleanup in 77 of 100 pairs. It did little for the time developers actually waited. Its p95 cancellation delay rose by 14% and terminal exit by 8%. Both exceed the 5% safeguard. Skipping Python exit handlers also complicates future tools that may need to flush state.

The [new recording](observed.jsonl) contains a warm-up pair and 100 measured pairs. All 202 sessions returned to an editable prompt, left the source alone, stopped the child and removed its endpoint. The earlier missing prompt is still unexplained. It stays in its own recording.

| Interval in ms | Normal p50 / p95 / max | Retained p50 / p95 / max | Median paired ratio | Retained wins |
| --- | --- | --- | ---: | ---: |
| Ctrl+C to editable prompt | 44.01 / 89.81 / 325.42 | 44.23 / 102.76 / 209.87 | 0.944 | 52 |
| Exit to terminal close | 1.52 / 10.22 / 28.13 | 1.65 / 11.07 / 36.46 | 1.017 | 48 |
| Exit to supervisor completion | 352.27 / 723.18 / 1120.32 | 247.36 / 528.04 / 736.64 | 0.712 | 77 |

Both arms used the same two CPUs at reduced priority. The machine also ran a separate model evaluation on two other CPUs and intermittent terminal churn. The cgroup reported 121 throttled periods during the recording. Median worker PSS at the active sample was 2,236,739 KiB and 2,236,713 KiB respectively. This is a sample during loading and use, with no proof of which token was being evaluated. It excludes other processes. The two exit intervals begin at the same instant and must not be added.

```sh
python3 -ISB experiments/local/exit/observed.py --audit experiments/local/exit/observed.jsonl
```

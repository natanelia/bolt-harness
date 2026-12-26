# What fits on the first screen

26 December 2026 · Linux 6.18.64 x86-64 · Intel Xeon Platinum 8573C · four-CPU quota · 16 GiB cgroup limit

**The most repeatable effect was lower file-backed memory.** For the empty prompt, median proportional set size (PSS) fell from 2,044 to 956 KiB in both series. The anonymous component stayed at 60 KiB. The program touched fewer executable pages. The on-disk executable grew by 112 bytes. Some latency results moved in opposite directions between series.

## What changed

The [reference build](control.jsonl) is `fdf7b23`. The [release](../platforms/builds.jsonl) is `53bdf00`. Both use the same Rust toolchain, guest profile and command behavior. The production difference is [Linux code placement](../../../src/provider/pages.ld). It groups terminal, argument parsing and first-read functions. Neither build needs a resident service or an account for these operations.

The [startup experiment](../../../scripts/bench_welcome.py) pairs fresh processes on pseudo-terminals with a warm file cache. We used eight executable copies per build and a randomized order on CPUs 2 and 3. Each invocation gets one warm-up per build. The driver checks the greeting, exact grant, file contents and final prompt, with no task state left behind. It times the bytes at the terminal. Human typing, display painting, a model and project execution are outside the experiment.

## First prompt

Numbers are **p50 / p95 in milliseconds** from process launch to the complete prompt. The [primary series](start.jsonl) used 100 pairs per form. We added [500 more pairs per form](confirmation/start.jsonl) after observing different directions of change. The website shows the original 100, including the slower median for plain `bh`.

| Command | Pairs | Reference | Release |
| --- | ---: | ---: | ---: |
| `bh` | 100 | 0.646 / 2.284 | 0.692 / 2.128 |
| `bh chat` | 100 | 0.950 / 3.007 | 0.591 / 2.681 |
| `bh tui` | 100 | 0.650 / 2.494 | 0.566 / 2.525 |
| `bh` | 500 | 0.682 / 2.470 | 0.571 / 2.401 |
| `bh chat` | 500 | 0.649 / 2.514 | 0.717 / 2.810 |
| `bh tui` | 500 | 0.638 / 2.745 | 0.602 / 2.196 |

In the original series the first file preview brought median PSS to 2,792 KiB on the reference and 1,832 KiB on the release. The [preselected-file run](layout.jsonl) reached 2,116 KiB on the release at its prompt, compared with 2,948 KiB. The [follow-up](confirmation/layout.jsonl) uses the same workload. Separate scripted agent requests sampled in that test reached 4,608 KiB after a citation, compared with 4,800 KiB on the reference. Empty prompts, preselected files, attached sessions and memory for a guest have different costs.

## Launch through a checked file preview

The [continuous series](preview.jsonl) sends `/read fee.py` followed by `/view fee.py` without interrupting the timing to sample memory. The last three rows use the [follow-up](confirmation/preview.jsonl). These are elapsed intervals. Adding individual phase percentiles would give an incorrect estimate.

| Command | Pairs | Reference | Release |
| --- | ---: | ---: | ---: |
| `bh` | 100 | 2.047 / 4.162 | 2.017 / 5.860 |
| `bh chat` | 100 | 2.200 / 4.688 | 1.875 / 3.898 |
| `bh tui` | 100 | 2.006 / 5.422 | 2.026 / 4.304 |
| `bh` | 500 | 2.020 / 5.366 | 1.999 / 5.346 |
| `bh chat` | 500 | 2.094 / 5.473 | 2.019 / 5.168 |
| `bh tui` | 500 | 2.088 / 5.683 | 2.008 / 6.250 |

For comparison, the fresh command probes timed 240 pairs per case on [CPU 2](commands-2.jsonl) and [CPU 3](commands-3.jsonl). Median one-file reads went from 2.677 to 2.482 ms on CPU 2, and 2.618 to 2.777 ms on CPU 3. Scripted one-decision answers also changed direction. These observations support the memory result. They cannot establish a general speedup or meet the PRD’s quality gates.

## Agent decisions, cancellation and bounded memory

| Exercise | Observation | Boundary |
| --- | --- | --- |
| [Code Mode](code-mode.jsonl) | One dependent search and exact read used two scripted decisions instead of three. Messages occupied 1,082 versus 1,590 bytes. Median process time was 14.043 versus 14.794 ms. Code Mode p95 was higher at 34.430 versus 28.350 ms. | 100 pairs, same cited answer. No provider inference, tokenizer or billing measurement. |
| [Idle input](chat.json) | p50 / p95 echo of 85 / 1,342 µs | 100 fresh idle terminals. |
| [Paused terminal](flow.jsonl) | p95 stop to peer disconnect 62.364 ms. Resuming output to a prompt took 2.243 ms at p95. | 100 new terminals, synthetic peer, no remote cancellation claim. |
| [Stream flood](streams.json) | p50 / p95 echo of 35 / 88 µs during a 500 MiB stream. Highest controller PSS at the echo samples was 5,540 KiB. A separate simultaneous 500 MiB flood on both pipes left required output unresolved. | 100 cooked terminal echo samples inside one task. The OS can echo these bytes itself. Producer and kernel memory are excluded. |
| [Repeated reads](churn.jsonl) | One controller peaked at 4,748 KiB prompt PSS, with growth up to 356 KiB. Ten controllers together peaked at 7,156 KiB, with growth up to 126 KiB per controller. No extra threads, descriptors or swap at the sampled boundaries. | 100 rounds, three 12 KiB pages per terminal from a 4 MiB file. Sampled after return to the prompt. Shared file pages contribute proportionally to each controller. |

The host was shared. Ambient CPU, memory and I/O samples belong to the host or cgroup and include other work. Timings used separate runs. Comparisons against other CLIs use different process environments. The paced retention experiments also use separate executable copies. No 48-hour result is claimed.

## Recheck

From a trusted full source or binary archive, run the following on Linux with Python 3.11 or newer. These commands validate the recorded rows without launching Bolt.

```sh
python3 -EsB scripts/audit_terminal.py
python3 -EsB scripts/bench_code_mode.py --audit evidence/alpha7/terminal/code-mode.jsonl
```

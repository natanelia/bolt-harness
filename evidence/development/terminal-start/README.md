# First prompt and first read

With an empty command line and a real terminal on input and output, Bolt can open the default session without constructing the command parser. The same path recognizes `bh chat` and `bh tui` with no options. A flag, an extra argument or a pipe uses the normal parser. Both routes still enter the same policy, budget, provider, cancellation and terminal handling code. A test compares all global settings, initial grants and provider settings with the parsed defaults. The [terminal exercise](../../../scripts/check_chat.py) revokes managed read access after the first response and checks that matching bytes are withheld.

## 100 paired starts per entry point

Earlier [b4b56f4](../large-file/b4b56f4.jsonl) and trial [77b59e8](77b59e8.jsonl) are fresh Rust release builds with the same checkpoint setting. Both report alpha.6. The trial executable is 192 bytes smaller. The harness rotates eight independent copies of each program. Each pair uses one invocation form. The order of forms and which binary goes first vary by round. Both binaries go first 50 times for each form after one excluded warm-up. See [all observations](paired.jsonl).

| Launch | Prompt p50 / p95 ms | Trial p50 / p95 ms | Trial faster | Prompt PSS KiB | Preview PSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| `bh` | 2.262 / 7.578 | 0.870 / 2.632 | 90/100 | 2,780 → 1,888 | 3,124 → 2,572 |
| `bh chat` | 2.654 / 6.415 | 0.799 / 2.258 | 94/100 | 2,776 → 1,888 | 3,120 → 2,572 |
| `bh tui` | 2.360 / 6.638 | 0.877 / 2.611 | 86/100 | 2,776 → 1,888 | 3,120 → 2,568 |

The clock starts immediately before launching a new process and ends after the complete prompt including its last cursor move. This excludes creating the pseudo-terminal. On `bh` median anonymous proportional memory at that prompt went from 124 to 60 KiB. File-backed memory went from 2,656 to 1,828 KiB. The process had one thread and three descriptors at that point. PSS is sampled while idle and excludes the driver. It is different from peak memory or allocation volume.

### Did the work simply move later?

A first `/view` was slower at the median for all three forms. A prompt on its own cannot establish time to useful evidence. We also summed the three timed intervals in each run, then calculated percentiles. The sum excludes the two pauses for validation and memory sampling. Results in milliseconds.

| Launch | `/read` median | `/view` median | Earlier active p50 / p95 | Trial active p50 / p95 | Trial faster |
| --- | ---: | ---: | ---: | ---: | ---: |
| `bh` | 0.476 → 0.499 | 1.068 → 1.506 | 4.685 / 12.017 | 3.275 / 6.699 | 74/100 |
| `bh chat` | 0.383 → 0.451 | 1.197 → 1.472 | 4.926 / 9.935 | 3.012 / 5.952 | 85/100 |
| `bh tui` | 0.443 → 0.369 | 1.423 → 1.552 | 4.911 / 11.203 | 3.181 / 6.624 | 73/100 |

The harness starts with no source grants, sends `/read fee.py` and then `/view fee.py`. It checks the full greeting, grant, revision prefix against an independent calculation, exact source and final prompts. The file contains 55 bytes. The terminal settings must be restored. There are no model requests or executions of project code.

## Environment and reproduction

26 December 2026. Linux x86-64, Intel Xeon Platinum 8573C, four CPU quota, 16 GiB cgroup limit, warm filesystem, shared machine, 90×24 pseudo-terminal. Periodic retention checks were active. These are local development observations. Native consoles, remote links, cold storage, other platforms and real model sessions need separate measurements.

```sh
python3 -EsB scripts/bench_welcome.py "$EARLIER" "$TRIAL" --cycles 100 --copies 8 --out samples.jsonl
python3 -EsB scripts/bench_welcome.py --audit evidence/development/terminal-start/paired.jsonl
(cd scripts && python3 -EsB -m unittest test_bench_welcome)
```

## One clock through the first file preview

In a [second run](continuous.jsonl) the driver immediately sent each command after the preceding prompt completed. The clock ran continuously from process launch through the final prompt of the file preview. Both output validation and memory sampling took place afterward. All three entry points reached the checked preview sooner at the median and p95. This includes selecting the source and screening it, with no sign-in or inference.

| Launch | Earlier p50 / p95 ms | Trial p50 / p95 ms | Trial faster | Preview PSS KiB |
| --- | ---: | ---: | ---: | ---: |
| `bh` | 6.618 / 13.633 | 3.911 / 7.523 | 92/100 | 3,124 → 2,568 |
| `bh chat` | 6.971 / 13.075 | 3.772 / 7.848 | 91/100 | 3,120 → 2,568 |
| `bh tui` | 7.299 / 18.428 | 4.089 / 8.734 | 92/100 | 3,116 → 2,568 |

Compare the two binaries within each experiment. This trial ran on logical CPUs 2 and 3 with other work on the shared machine. Scheduling and sampling changed between experiments.

```sh
taskset -c 2,3 python3 -EsB scripts/bench_welcome.py "$EARLIER" "$TRIAL" --continuous --cycles 100 --copies 8 --out through.jsonl
python3 -EsB scripts/bench_welcome.py --audit evidence/development/terminal-start/continuous.jsonl --continuous
```

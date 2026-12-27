# Bolt 5.0.0-alpha.9 measurements

26 December 2026 · Development preview · Linux x86-64 · [Build inputs](INPUTS.md) · [Reproduce the observations](#offline-audit)

The most visible improvement was stopping a task when its output pipe was full. All 100 interrupted runs returned the cancellation code in alpha.9. None did in alpha.8. Two workloads still need attention. Grouped search over 8,192 small files trailed Codex, and opening the first 10 of 10,000 sessions missed the p95 target.

## Work a developer can hand off

- The [checkout task](offline/README.md) produced a private fix for the disappearing shipping fee. The independent checker accepted the same change. Four original tests and 18 additional cases passed. Human review is pending.
- In the [stale-link task](lanes/README.md), two plausible wrong fixes failed. With a scripted agent, the first eligible patch arrived after 12.601 s. Delivery took 12.604 s including the rejected edit. The standalone checker took 9.782 s for the correct external diff. These are single runs. Guest work accounted for most of the wait. The controller, guest and tool memory figures have different scopes.
- In the [grouped search study](tools/README.md), combining independent lookups over 56 approved files lowered median tool time from 7.478 to 4.334 ms. The end-to-end process medians were 27.979 and 23.913 ms.

## How quickly Bolt responds

Linux 6.18.64 · Intel Xeon Platinum 8573C · CPU quota of four cores · 16 GiB cgroup limit. Each row below has 100 measured runs per condition. Times use nearest-rank p50 and p95 in milliseconds. Links give the inputs, raw observations and scope of each clock.

| Workload | Bolt p50 | Bolt p95 | Reference p50 | Reference p95 |
| --- | ---: | ---: | ---: | ---: |
| [First prompt](terminal/prompt.md) | 0.589 | 2.492 | 0.619 alpha.8 | 2.169 |
| [Stop with a blocked reader](terminal/interrupt.md) | 20.244 | 26.209 | 1,256.995 alpha.8 | 1,267.126 |
| [First 10 of 10,000 sessions](terminal/README.md) | 53.291 | 76.899 | 52.024 alpha.8 | 87.689 |
| [Four literals, one 32 MiB file](files/README.md) | 74.937 | 141.152 | 127.869 Codex | 235.999 |
| [Four literals, 1,024 files totaling 4 MiB](files/README.md) | 42.601 | 87.018 | 98.834 Codex | 194.389 |
| [Four literals, 8,192 files totaling 4 MiB](files/README.md) | 223.153 | 498.065 | 151.907 Codex | 291.661 |
| [Eight excerpts from 32 MiB](files/README.md) | 75.949 | 130.118 | 136.778 Codex | 273.999 |

The warm Codex app server ran ripgrep with four workers for search and sed for excerpts. Bolt’s terminal search included a live recheck. For excerpts Bolt started a new process. Direct ripgrep finished the 8,192-file search in 62.817 ms at the median. Direct sed took 63.808 ms for excerpts. A harness can speed up dispatch and still have substantial file-handling costs.

The [five-CLI study](cli/README.md) measures startup and memory for Bolt, Codex, Claude Code, Antigravity and Pi. Four also completed small scripted read and edit tasks. Antigravity lacked a matched offline route. Different CLIs reached different screens. The results exclude live generation and establish no ranking of model quality, billing or accepted real-world fixes.

## Memory and limits

At the first prompt, median controller PSS was 1,072 KiB, up 72 KiB from alpha.8. Median executable mapping PSS rose by 76 KiB over the same samples. After a file preview the total increase was 200 KiB. These measures overlap. The [terminal report](terminal/README.md) separates prompt, flood, burst and recovery samples. The [file report](files/README.md) lists a separate peak-RSS trial. None represents the whole machine.

[Six target binaries were built](platforms/README.md) with 589 LLVM modules. Only Linux x86-64 ran natively here. The other checks used emulation, Wine or static Mach-O inspection. Native Apple Silicon, Intel macOS, Windows and Linux ARM64 remain unvalidated. The [formal checks](../../formal/README.md) exercise bounded models. They do not prove the implementation enforces every property.

## Offline audit

From the complete release source tree on Linux with Python 3.11 or later, run

```sh
python3 -EsB scripts/check_release9.py
python3 -EsB scripts/check_release9.py --binary /path/to/bh
```

The first command verifies the recorded observations, both checker reports, the offline provider fixtures and the comparisons. The second also checks the Linux x86-64 binary against the build record. A release builder may pass `--capture` with its saved build directory to check executable and LLVM bytes. The observation digest excludes prose and a separately validated optional paced run. The audit never treats an incomplete paced run as finished. A 48-hour soak, live account study, independent developer pilot and native validation remain open.

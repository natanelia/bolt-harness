# Why 8,192 small files take longer to search

**File count dominates this measurement.** The generated tree holds the same 4 MiB of TypeScript in every round. Each fresh Bolt process searches the directory for four literals, checks the tree again and exits. On the largest tree, Linux kernel work took a median **70% of child CPU time**. In every one of its 100 measured runs the kernel took more CPU time than user space.

| Files | Wall p50 / p95 ms | First pass p50 ms | Recheck p50 ms | System CPU p50 ms | Median system share |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 21.45 / 49.92 | 10.40 | 6.21 | 4.63 | 24.9% |
| 1,024 | 44.19 / 102.56 | 21.76 | 17.84 | 26.66 | 58.8% |
| 8,192 | 198.81 / 540.64 | 94.02 | 87.37 | 137.61 | 70.0% |

The share is calculated within each sample before taking the median. The median paired change in system CPU between 1 and 8,192 files was 134.882 ms. This includes all kernel work on behalf of that child. It cannot assign time to individual calls.

## What generates the work

A separate [count-only run](counts.txt) varied the number of files from 1 to 128 with a fixed total of 64 KiB. Each additional leaf per walk accounted for two `statx`, two `fstat`, two `read`, one `openat2` and one `close` in the difference. These eight calls include checking the name and descriptor around the read and confirming EOF. All timings above come from untraced runs.

Faster hashing alone leaves that cost in place. Previous experiments with [direct file APIs](../leaf-reader.md) and [parallel readers](../paired.md) kept both checks and failed to improve the largest case. A reusable frozen selection would answer a different question from a new search of a changing tree. Any such experiment needs to include capture time, check membership and disclose which revision the result describes.

## Method

[Raw observations](cpu1.jsonl) · [timing driver](../../../experiments/search/directory_cpu.py) · [call counter](../../../experiments/search/directory_counts.py) · [independent audit](../../../experiments/search/audit_directory.py)

- Linux x86-64, Intel Xeon Platinum 8573C, logical CPU 1, shared host, warm generated files, alpha.7 release executable. Packaging and verification ran concurrently. The slow tail shows why absolute elapsed times here need caution.
- Each of 100 randomized triples follows one warm-up triple. The driver checks the entire result, including all locations and the full revision rebuilt in Python, the input before and after and the executable digest. Python measures child CPU with `getrusage` around one invocation. The audit recomputes fixture bytes, expected locations, order and summary values. The saved revision includes ephemeral inode identities.
- Even a one-file directory uses `--context .` and the same directory revision scheme. [The interactive comparison](../../alpha7/files/README.md) uses a different launch path and supports the specialized single-file reader. Keep those measurements separate.
- No provider calls or project code execution. No private developer files, caches or previously recorded match lists are needed.

## Repeat

From the project root with Python 3.11+ on Linux, run the last command alone to check the saved results. For a fresh run, set `BH` to the absolute path of the Linux x86-64 alpha.7 binary. The count step requires `/usr/bin/strace` and permission to trace that child. Substitute the two new outputs in the audit command for a reproduction on CPU 1.

```sh
d=evidence/development/directory
e=experiments/search
taskset -c 1 python3 -ISB "$e/directory_cpu.py" "$BH" --cycles 100 --out trial.jsonl
python3 -ISB "$e/directory_counts.py" "$BH" > counts.txt
python3 -ISB "$e/audit_directory.py" "$d/cpu1.jsonl" "$e/directory_cpu.py" "$d/counts.txt"
```

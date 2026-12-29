# Does parallel search help in Sandboxed?

The [project comparison](../files/README.md) measures a different path. This experiment tests two questions in an eligible folder outside the current project, using the [same protocol](../../../experiments/search/folder-workers/README.md) as the earlier development build. The model makes no decisions. The primary outcome is the median of the matched parallel-to-serial ratios for the first question. Keep all slower results and disclose the cost in CPU time and memory. This repeat cannot justify changing the default or any cross-harness ranking.

## Collect

Use the [Linux x86-64 build](../platforms/README.md), a fresh output file and CPUs 0 through 3 after the five-client experiment stops. Each pair starts with `/status` to retire the earlier comparison. Use the same 8,192 generated Python files, 512 bytes each. Ask for two specific identifiers and one absence, then ask for two different identifiers and another absence. Keep membership and contents stable. One warm-up pair precedes 100 measured pairs in balanced, shuffled order.

The [driver](../../../experiments/search/folder-workers/measure.py) checks every displayed filename, line and excerpt. It checks both passes on the first parallel read and requires the full new observation to match the first for the second read. It checks for model requests and compares the fixture before and after. Stop on any mismatch. Run with a writable private temporary directory and working local sockets.

```sh
lab=experiments/search/folder-workers
taskset -c 0-3 python3 -ISB "$lab/measure.py" --binary "$BH" --capture "$OUT" --rounds 100
python3 -ISB "$lab/measure.py" --audit "$OUT"
```

Report the arithmetic median and nearest-rank p95 in milliseconds. Access checks, terminal submission, display and the next prompt count toward each measurement. The CPU clock is coarser and counts the whole process. PSS samples are taken back at the prompt. Both terminals share executable pages. The maximum sampled VmHWM is an approximate process peak.

## Results on the release executable

[All paired observations](results.jsonl) · Linux 6.18.64 x86-64 · Xeon Platinum 8573C · four-CPU quota · no throttled periods. The machine was shared with offline checks. This trial ran after the CLI tasks ended.

| Command | Standard, median / p95 ms | Three readers, median / p95 ms | Parallel wins | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| First question | 148.098 / 220.528 | 89.489 / 135.288 | 98 / 100 | 0.592 |
| Second question | 83.395 / 103.970 | 53.290 / 73.757 | 97 / 100 | 0.664 |
| Both | 232.031 / 312.171 | 145.560 / 195.314 | 99 / 100 | 0.621 |

Over both queries median CPU time rose from 220 ms to 290 ms. Its sampling interval was 10 ms. At the next prompt median PSS rose from 2,652 to 2,704 KiB and maximum observed VmHWM from 5,236 to 5,632 KiB. Both terminals reported three threads and four descriptors. No model request reached the listener.

For an occasional local search on a wide tree where CPU is available, try the [explicit option](../../../docs/SEARCH8192.md#local-searches-across-folders). It trades more CPU for a shorter wait on this host. The trial leaves performance on a contended machine and behavior across more varied trees open.

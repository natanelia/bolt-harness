# Opening a saved local model

28 December 2026 · [Study plan](../STUDY.md#saved-local-model-profile) · [Raw pairs](launch.jsonl) · [Driver](../../../scripts/bench_local_chat.py) · [Local launcher](../../../integrations/local/native/README.md)

**How soon can I start typing?** With the saved profile, the editable prompt arrived in 3.62 ms at the median. Bolt and its waiting helper together used 1,299 KiB of proportional memory. Both measurements were lower in all 100 pairs. No prompt was submitted and the model was still unloaded at sampling time.

| Launch path | Prompt p50 / p95 (ms) | Both processes PSS p50 / p95 (KiB) | Terminal PSS p50 / p95 (KiB) | Helper PSS p50 / p95 (KiB) | Logical bytes read, p50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct Python | 1,416.29 / 1,709.73 | 12,792 / 12,796 | 611 / 615 | 12,181 / 12,185 | 1,121,274,767 |
| Saved profile | 3.62 / 6.09 | 1,299 / 1,335 | 611 / 615 | 688 / 720 | 2,921 |

Creating the saved profile took **1.776 seconds** in a single observation, including a digest of the whole model. The direct bridge checks the model on every launch. The saved route checks metadata when opened. Its first model request pays for the digest again, interpreter startup, loading weights and inference. These measurements cannot predict time to the first answer.

## What was measured

Bolt 5.0.0-alpha.11, bh-local 0.3.0, Python 3.12.14 and the same 1,117,320,768-byte Qwen2.5-Coder-1.5B-Instruct Q4_K_M file. Both routes used two threads and a 4,096 MiB address space limit with guidance and prefix reuse off. The empty working directory stayed unchanged. Each launch opened a new pseudo-terminal, reached the same prompt, checked the process family and memory, then closed both processes.

Linux x86-64 6.18.64, Intel Xeon Platinum 8573C, logical CPUs 0–1, warm file cache, one discarded warm-up pair and 100 measured pairs in randomized order with seed 834719. Other terminals remained open on the same machine. PSS divides shared resident pages among their current users. The controller had multiple users here, so compare the two arms within this study. Each combined value sums the two processes before calculating nearest-rank quantiles. Linux `rchar` counts logical reads, including cache hits and terminal I/O. It cannot measure physical disk traffic.

## Repeat or audit

Use a new, empty output location. The capture needs the exact binaries and model identified in the log header. Offline replay needs only Python and the recorded files.

```sh
taskset -c 0,1 python3 -IB scripts/bench_local_chat.py --binary "$BH" --launcher "$STARTER" \
    --gguf "$MODEL" --rounds 100 --capture "$OUT/launch.jsonl"
python3 -ISB scripts/bench_local_chat.py --audit evidence/alpha11/local/launch.jsonl
python3 -EsB scripts/check_release11.py --local evidence/alpha11/local/launch.jsonl --require local
```

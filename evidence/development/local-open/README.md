
# Opening Bolt Local on Linux

**Next launch, before submitting a question.** With the saved profile, the prompt appeared in 4.11 ms at the median and 9.27 ms at p95. The idle terminal plus its waiting process used 3.50 MiB of proportional memory at the median. This includes both processes. Opening the same terminal with the Python bridge directly checked the full model file on every launch.

| Start | Prompt p50 / p95 (ms) | Combined PSS p50 / p95 (KiB) | Waiting peer PSS p50 (KiB) | Bytes read p50 |
| --- | ---: | ---: | ---: | ---: |
| Direct Python | 1520.13 / 2461.73 | 15,284 / 15,292 | 12,380 | 1,121,266,499 |
| Saved profile | 4.11 / 9.27 | 3,588 / 3,620 | 684 | 3,441 |

The saved route opened faster and had lower PSS in all 100 pairs. Creating its profile took **5.999 seconds** in one observation, including the initial model hash. The model is checked again before first use. A question still incurs verification, runtime loading and inference. These idle figures exclude those costs. PSS accounts for resident pages shared with other processes at the sample instant. The bytes column is the sum of Linux `rchar` for both processes. It includes cached reads and terminal I/O and does not measure physical disk traffic.

[Raw pairs](launch.jsonl) · [Driver](../../../scripts/bench_local_chat.py) · [Launcher](../../../integrations/local/native/README.md)

## Method

A fresh PTY opens the actual alpha.10 app in an empty project. Timing starts before launching the process and ends at a usable Local prompt. The check verifies both executable identities and that no model or native inference runtime is mapped. It samples memory after the prompt, sends `/exit` and checks both processes and the temporary peer directory. The saved profile explicitly requests additional guidance and prefix retention for parity with the direct route. Both used two threads and the same pinned Qwen2.5-Coder-1.5B-Instruct Q4_K_M file (1,117,320,768 bytes). No prompt was submitted.

One warm-up pair excluded, then 100 pairs in randomized order with seed 834719. Intel Xeon Platinum 8573C on Linux x86-64 6.18.64, CPUs 0–1, Python 3.12.14. Same host as the long interactive soak. One throttled interval out of 1,755. Warm file cache, no attempt to simulate first installation, eviction, another OS or a different model. The isolated controller PSS may vary with executable sharing. Compare the two treatments from this capture.

Reproduce the original capture using the source at `1b83ad8` with the executable and launcher hashes in the header. The current reader also accepts the exact archived record for offline replay. New captures use the [alpha.11 profile](../../alpha11/STUDY.md#saved-local-model-profile).

```sh
taskset -c 0,1 python3 -IB scripts/bench_local_chat.py --binary "$BH" --launcher "$STARTER" \
    --gguf "$MODEL" --rounds 100 --capture "$OUT/launch.jsonl"
python3 -ISB scripts/bench_local_chat.py --audit evidence/development/local-open/launch.jsonl
```

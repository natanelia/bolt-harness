# Opening a local chat

In 100 paired warm launches on this Linux host, the saved profile reached the editable prompt sooner and used less combined proportional memory in every pair. The test stopped at the prompt. It does not measure the wait for a model’s first answer.

| Path | Time to prompt, median / p95 | App and helper PSS, median / p95 | Logical bytes read, median |
| --- | ---: | ---: | ---: |
| Direct Python | 1,483.48 / 2,242.57 ms | 15,371 / 15,377 KiB | 1,121,274,767 |
| Saved profile | 3.90 / 6.38 ms | 3,584 / 3,620 KiB | 2,921 |

The saved profile took 8.88 seconds to create in a single observation. The direct route validates the entire file at startup. The saved route checks metadata to open the terminal. Model validation, interpreter startup and the model load still cost time on first use. A change in the pinned inputs stops the launch. Logical reads include filesystem cache hits.

## Why PSS differs from the previous release

Linux counts each resident page in a process’s RSS. It divides shared pages among their users for PSS. The [prior launch study](../../alpha11/local/README.md) ran while other terminals shared pages. The measured gap between RSS and PSS changed sharply.

| Saved profile, 100 launches per build | Terminal RSS median | Terminal PSS median | Median RSS minus PSS | Helper PSS median |
| --- | ---: | ---: | ---: | ---: |
| [Alpha.11](../../alpha11/local/launch.jsonl) | 2,976 KiB | 611 KiB | 2,365 KiB | 688 KiB |
| [Alpha.12](launch.jsonl) | 2,900 KiB | 2,896 KiB | 4 KiB | 688 KiB |

The terminal’s median resident size decreased 76 KiB even as its share of the resident pages increased. The helper stayed level. The [paired first-prompt study](../interactive/README.md) is the better control for comparing versions. Its default start uses a different route.

## Reproduce the calculation

The [driver](../../../scripts/bench_local_chat12.py) reused the same [launch procedure](../../../scripts/bench_local_chat.py) with the controller identity pinned to alpha.12. The saved route used bh-local 0.3.0, the existing 1,117,320,768-byte Qwen2.5-Coder-1.5B-Instruct Q4_K_M file and Python 3.12.14. Both paths used two threads, a 4,096 MiB address-space limit, guidance off and prefix reuse off. One warm-up pair was discarded before 100 randomized pairs with seed 834719. The host was a shared Xeon Platinum 8573C on Linux x86-64, CPUs 0 and 1. Other comparison work was running on CPUs 2–4.

The first setup attempt stopped at the previous recorder’s executable pin, before any measurement. A new version-specific driver passed a one-pair setup check. Its identity was finalized before the recorded run. Recheck the public results without a model using `python3 -EsB scripts/check_release12.py --local evidence/alpha12/local/launch.jsonl --require local`.

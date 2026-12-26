# When several agents start together

With an explicit shared memory pool, the updated controller answered all 2,400 requests that fit and refused the 700 that exceeded the pool in this test. The previous controller answered 1,849 under the same ceilings. An additional 551 requests completed. Most batches took slightly longer to decide, particularly with ten simultaneous starts.

A new controller must first acquire a short lock on the reservation ledger. The [previous build](fd97358.jsonl) declined immediately on contention, even if the last writer was about to release the lock with room to spare. The [new build](8e4f1aa.jsonl) uses a bounded wait before reading the current ledger. It validates the identity and exclusivity of the lock, cancellation, deadline and current capacity. This changes no default for tasks outside `--pool-mib`. No waiting task starts a tool, contacts a provider or retries a previous effect.

## What happened

Each row contains 100 measured batches for each build. A slot in this workload means 32 MiB of reserved controller capacity. The pool also has one 128 MiB margin. The client holds every admitted task at its first decision until all admission attempts finish. This makes the expected capacity exact. For example, four starts competing for a 224 MiB pool can admit three. A total of 3,100 requests per build includes both capacity-limited rows.

| Concurrent starts | Slots | Requests answered, old → new | Busy refusals, old → new | Capacity refusals, old → new | Batches filling every slot, old → new |
| ---: | ---: | ---: | ---: | ---: | ---: |
| [1](pool-1-1-1.jsonl) | 1 | 100 → 100 | 0 → 0 | 0 → 0 | 100 → 100 |
| [2](pool-1-2-2.jsonl) | 2 | 164 → 200 | 36 → 0 | 0 → 0 | 64 → 100 |
| [4](pool-1-4-4.jsonl) | 4 | 235 → 400 | 165 → 0 | 0 → 0 | 12 → 100 |
| [4](pool-1-4-3.jsonl) | 3 | 213 → 300 | 182 → 0 | 5 → 100 | 41 → 100 |
| [10](pool-1-10-10.jsonl) | 10 | 742 → 1,000 | 258 → 0 | 0 → 0 | 7 → 100 |
| [10](pool-1-10-4.jsonl) | 4 | 395 → 400 | 287 → 0 | 318 → 600 | 96 → 100 |

The clock starts at the first launch in a batch and stops when every process has reached its first decision or declined the request. This includes process scheduling, argument parsing, source inspection and the initial task plan. It excludes supplying the scripted answer after the barrier. An early refusal can make this interval shorter. Even the previous build could reach a decision quickly for a batch with very few successful requests.

| Starts / slots | Median ms, old → new | p95 ms, old → new |
| --- | ---: | ---: |
| 1 / 1 | 4.47 → 4.29 | 8.20 → 8.95 |
| 2 / 2 | 6.24 → 6.41 | 10.27 → 10.78 |
| 4 / 4 | 8.65 → 9.81 | 16.01 → 14.79 |
| 4 / 3 | 8.17 → 9.48 | 14.31 → 13.94 |
| 10 / 10 | 18.74 → 21.06 | 29.05 → 32.61 |
| 10 / 4 | 17.61 → 18.12 | 25.86 → 26.34 |

## How to repeat

26 December 2026 on shared Linux x86-64, Xeon Platinum 8573C, four CPUs of quota, 16 GiB. Each binary used Rust 1.100.1, a locked release build with checkpoint support and 93 verified LLVM modules. The executable grew 1,408 bytes. The build records identify the binaries in every log. Build times include other activity and are unsuitable for compiler comparisons.

The [driver](../../../scripts/bench_pool.py) uses one warm-up per arm and condition and randomizes arm order in each pair. Fresh processes and empty state directories ask about a small local file. Each admitted task completes a scripted inspection and answer. The driver checks the exact number of live peers in each receipt and that refused requests end before any decision. The measurement excludes live inference, guest execution, review and host publication. A separate ten-terminal retention trial occasionally wakes during the experiment. Operating systems may delay wakeups. See the [scheduling model](../gate-wait.json) and [admission contract](../../../docs/RUNTIME.md#shared-memory-admission) for the bounded behavior on other schedules.

Set `OLD` to the executable at `fd97358` and `NEW` to `8e4f1aa`. The first command reads existing logs without creating sessions. The second runs the four-client condition.

```sh
python3 -EsB scripts/bench_pool.py --audit evidence/development/admission/pool-*.jsonl
python3 -EsB scripts/bench_pool.py "$OLD" "$NEW" --workers 4 --slots 4 --cycles 100 --out new.jsonl
```

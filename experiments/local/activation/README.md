
# When the first local message loads a model

Bolt Local 0.2.0 [opens the prompt without Python](../../../evidence/development/local-open/README.md). What happens when the first question needs it? One profile run read a 1,117,320,768-byte model twice in the local worker before the first decision. Two parts of the same trusted process each computed the full SHA-256. The CPU backend also had permission to allocate extra buffers for repacked weights. Keeping those buffers might be worth the cost for a long chat.

This development experiment uses fresh processes with no user checkout and no tool dispatcher. It leaves the released terminal and the current package alone.

## What changes

| Trial | First use | Model memory |
| --- | --- | --- |
| released | The saved descriptor is checked by the launcher and again by the binding adapter | llama-cpp-python defaults |
| single | Check all bytes once against the required SHA-256 before any native model construction | Same as released |
| mapped | Same as single | Disable the binding’s optional extra weight buffers on this CPU model instance only |

The [single verification prototype](verified.patch) checks the original pinned descriptor against a fresh open of that descriptor, uses a bounded 256 KiB read buffer, checks EOF, compares file identity, length and change times before and after hashing, and checks again after model construction. It observes cancellation every 8 MiB during hashing, and before and after construction. Failure consumes this activation attempt. There is no unverified digest shortcut. Manual setup and later activations still need separate full checks. An operator must choose a trusted model on stable storage. None of the arms can make mutable mapped weights immutable, diagnose every native failure or guarantee erasure.

The [second patch](mapped.patch) changes one pinned Python binding’s model parameter before the model instance is constructed. It requires CPU-only 0.3.19, memory mapping and the expected flag. It does not replace a library, change an installed package or override process-wide settings. A change to tensor layout can alter evaluation speed and numerical results. Lower startup time alone does not justify the change.

## Test plan

One excluded warm-up per arm, then all six possible orders in a seeded rotation. The [driver](measure.py) uses real, scripted alpha.10 read-only chat to obtain a bounded model request for a synthetic Python source question. It passes the same request to each measured worker without any key, endpoint or earlier cache. Each worker starts from a fresh interpreter, loads the local GGUF and generates the complete first action twice with a reset between them. No action is dispatched. We compare reported token counts, action type and full action digests. This isolates activation cost, first decision and the cost of one more decision after loading. It cannot measure patch acceptance or a whole chat. CPU threads, context, batch size and address-space limit are two, 16,384, 512 and 4096 MiB respectively.

Compare loading time, time through the first full decision, the next decision and peak resident memory. Require matching outputs and investigate any slowdown above 5%. Six rounds are a screen. A strong improvement needs new cases, more runs, release-native testing and independent correctness checks before it can become a default.

```sh
d=experiments/local/activation
python3 -ISB -m unittest discover -s "$d"
taskset -c 0,1 python3 -IB "$d/measure.py" --binary "$BH" --gguf "$MODEL" --rounds 6 --capture "$OUT.jsonl"
python3 -ISB "$d/measure.py" --audit "$OUT.jsonl"
```

The [build helper](variant.py) constructs each variant in a temporary directory and pins both source files before use. [Loader tests](test_variant.py) cover an incorrect digest with unchanged length, a different path or file descriptor, cancellation during a read or model construction, a moving name and metadata changes during a load. [Measurement tests](test_measure.py) reject missing decisions, impossible usage, excess virtual memory and an incorrect byte count. The first load-only diagnostic did not enter the trial because a 110-byte native warning reached its output. It reported that the chosen context is shorter than the model's training context. The driver accepts that exact diagnostic or silence.

## Two identical decisions on a warm filesystem

On 28 December 2026, all 42 decodes in [the six balanced rounds and three warm-ups](decisions.jsonl) chose exactly the same inspection. Each took 308 input and 24 output tokens. No earlier cache, credentials, real source or actual tools were available. Timings are in seconds from the beginning of the measured load or the start of the second decision. Peer peak is Linux VmHWM through both decisions. The first request includes load time.

| Loader | Median load | Median through first action | Median second action | Median peer peak |
| --- | ---: | ---: | ---: | ---: |
| Released | 5.887 | 20.480 | 14.081 | 2,324.4 MiB |
| One verification | 7.487 | 23.054 | 13.831 | 2,324.1 MiB |
| One verification, mapped weights only | 2.275 | 25.950 | 22.116 | 1,726.7 MiB |

**Keep the extra CPU buffers enabled by default.** Removing the buffers saved 597.7 MiB at the median peak, yet it delayed both useful actions. The second took 57% longer. The single verification experiment removed roughly one model's worth of bytes from the process read counters (2,245.2 MB down to 1,127.9 MB). Those counters do not measure physical disk traffic. Its elapsed loading time was variable and the six rounds do not establish a latency gain.

This is one read request on one CPU host, an Intel Xeon Platinum 8573C, Linux 6.18.64 and Python 3.12.14. Workers were fresh, with CPUs 0 and 1 and already resident data. Other work on the machine included a low-frequency terminal soak, compilation and independent tests on other cores. The samples are too few to estimate tail latency, report overall savings or infer equivalent accuracy. No result here changes a shipped default.

Audit all attempts with `python3 -ISB experiments/local/activation/measure.py --audit experiments/local/activation/decisions.jsonl`.

## Repeat the activation measurement without decoding

A separate [102-round recording](activate.jsonl) isolates worker activation on the same CPU host. It includes 306 measured worker starts, all six orders repeated 17 times, plus three excluded warm-ups. The processes were fresh. The GGUF and filesystem were warm. This measures the lazy load after interpreter startup. It excludes sign-in, the controller launch, profile creation, first decoding, tool work and user review. Other cores hosted a low-frequency terminal soak, release compilation and tests. These timings do not describe an idle or cold-disk machine.

| Loader | p50 | p95 | Median RSS when ready | Faster than released within the same round |
| --- | ---: | ---: | ---: | ---: |
| Released | 5.701 s | 9.165 s | 2,187.4 MiB | — |
| One verification | 4.141 s | 6.355 s | 2,187.8 MiB | 93/102 |
| One verification, mapped weights only | 2.593 s | 3.980 s | 1,590.8 MiB | 102/102 |

The larger trial changes the estimate for **one verification**. It cut the paired median activation time by 1.595 seconds. Both the original and the prototype read all 1,117,320,768 model bytes against the pinned SHA-256 before model construction. Removing a second full read saved time while keeping the CPU buffers. That makes the single-verification loader worth testing in the launcher together with startup cleanup. The lower memory variant still has the [slower second decision](#two-identical-decisions-on-a-warm-filesystem).

```sh
d=experiments/local/activation
taskset -c 0,1 python3 -IB "$d/measure.py" --gguf "$MODEL" --scope activation \
  --rounds 102 --seed 34891 --load-only --capture "$OUT.jsonl"
python3 -ISB "$d/measure.py" --audit "$d/activate.jsonl"
```

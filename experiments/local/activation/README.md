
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

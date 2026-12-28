# Cancel a load and ask another question

Bolt Local 0.3.0 development launcher `c637d85`, Bolt alpha.11 development terminal `4650203`, Linux x86-64, Intel Xeon Platinum 8573C. The [PTY test](../../../scripts/check_local_supervised.py) used the offline Qwen2.5-Coder-1.5B-Instruct Q4_K_M with llama-cpp-python 0.3.19, two CPU threads, a 4 GiB worker address-space limit and a pinned 1,117,320,768-byte model. Each run has its own synthetic home, controller and project. The machine was shared with other CPU work.

A first message in **Sandboxed** started model verification. The observer waited until the newly opened descriptor had read the requested percentage, sent Ctrl+C, saw the cancelled editor and checked that the temporary verification stream had closed without mapping the model. It selected **Read only**, then asked for a value and source. The original terminal, supervisor and interpreter stayed alive. The desired response was `Grey` with `label.ts:1`. A sibling file with the same basename said `Blue`.

| Configuration | Offset seen | Interrupt to editor | To stream close observed | Next message |
| --- | ---: | ---: | ---: | --- |
| [Default, earlier](defaults-25.json) | 280,494,080 B | 16.033 ms | 26.833 ms | Correct with citation |
| [Default, later](defaults-60.json) | 673,972,224 B | 13.336 ms | 13.925 ms | Correct with citation |
| [Optional prefix reuse](reuse-prefix-25.json) | 282,853,376 B | 9.289 ms | 20.203 ms | Correct with citation |
| [Optional guidance](additional.json) | 283,377,664 B | 11.287 ms | 21.854 ms | Repeated reads, no answer |

The three successful follow-ups each counted 1,123,276,760 additional bytes of process reads. Those counters include unrelated reads. [Independent model checks](../../../formal/activation/README.md) and the descriptor tests cover full verification. Prefix retention was enabled on one run. No cache-hit rate can be inferred here. These individual examples do not estimate tail latency or typical answer time.

The same repeated reads occurred with guidance and reuse together, including an uninterrupted control. No claimed delivery. An earlier observer lost a transient `fdinfo` entry during launch and the interrupted harness reported a cleanup failure. The revised observation retries a closed numeric entry up to four times, never the model task. The [six startup and 16 terminal cases](additional.json) used [synthetic fixtures](../../../experiments/local/supervision/terminal.py). These check refusal and preservation of unexpected files as well as clean exits. Killing the supervisor can leave private files. A Linux process is still subject to kernel delays.

To recreate the native checks with the two pinned builds and the trusted model, put the two executables together in `INSTALL` with the exact `integrations/local/chat.py` and `peer.py` from the launcher revision. The guided case is a recorded failed answer.

```sh
for percentage in 25 60
do
  taskset -c 0,1 "$PYTHON" -IB scripts/check_local_supervised.py --install "$INSTALL" \
    --gguf "$GGUF" --infer --interrupt-at "$percentage"
done
taskset -c 2,3 "$PYTHON" -IB scripts/check_local_supervised.py --install "$INSTALL" \
  --gguf "$GGUF" --infer --interrupt-at 25 --reuse-prefix
```

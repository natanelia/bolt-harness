# Ctrl-C with a full output pipe

The [alpha.8 probe](../../../evidence/alpha8/terminal/client-output.jsonl) identified a case in which the saved task was cancelled, but the caller got exit 5 instead of 130. We repeated all six synthetic Linux cases against an [isolated build](build.json) of the delivery change before combining it with other maintenance work. Both used the production release profile and the checkpoint feature. Each CLI launch used a new temporary directory and a 4 KiB pipe. These checks need no network, provider, guest or developer project.

| Case | Required exit | Alpha.8 | [Delivery change](candidate.jsonl) | Stored outcome |
| --- | ---: | ---: | ---: | --- |
| Complete answer | 0 | 0 | 0 | Answered |
| Disconnect before final result | 5 | 5 | 5 | Answered |
| Disconnect during read | 5 | 5 | 5 | Partial |
| Pause during read | 5 | 5 | 5 | Partial |
| Interrupt during input | 130 | 130 | 130 | Cancelled |
| Interrupt during read | 130 | 5 | 130 | Cancelled |

The last case left a grouped observation blocked on stdout and a second action waiting on stdin. Both builds stopped after the first decision, with the file intact. With alpha.8 a barrier timeout hid the higher-priority exit. The change watches cancellation during blocked flushes and preserves the stronger error while reporting a delivery failure. It still gives a responsive writer a chance to flush the cancellation event. It leaves a committed receipt intact.

One run went from 1,275.97 ms to 31.69 ms between the interruption and observed exit. This includes parent scheduling and Python’s polling backoff. Treat it as a reproduction. It cannot establish a latency distribution.

## Reproduce on Linux

Use Python 3.11+ from the root of a source tree or an extracted single-platform package. The [driver](../../../scripts/check_client_output.py) also reads back each task with `bh review` and `bh recover`. Missing terminal output is unknown to the subscriber until it checks that saved result.

```sh
python3 -ISB scripts/check_client_output.py ./bh > output.jsonl
python3 -ISB experiments/terminal/delivery/model/verify.py --observations output.jsonl
```

The [TLA+ exercise](model/README.md) separates delivery from the durable outcome. [tla-ts](model/report.json) and [TLC](model/report-tlc.json) each reached 220 states, rejected 14 deliberately incorrect variants and found 13 witnesses. The model covers a single task and subscriber. It cannot establish process responsiveness.

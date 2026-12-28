# What the developer waits for

28 December 2026 · [Linux x86-64 executable](../platforms/README.md) · [Study plan](../STUDY.md) · [Offline checks](../../../docs/RELEASE11_CHECKS.md)

**A warm default launch reached an editable prompt in 0.728 ms at the median and 2.614 ms at p95.** A separate series reached a checked file excerpt in 1.635 ms and 2.404 ms. These measure local work up to terminal output. They exclude terminal emulator drawing, network time, model startup and inference.

## Launch and first read

Each cell below shows median / p95 milliseconds from 100 warm launches on Linux 6.18.64, Intel Xeon Platinum 8573C. The paired control used [alpha.10](../../alpha10/platforms/README.md) in this experiment. The [prompt timer](welcome.jsonl) stops at the final cursor move. The [continuous timer](continuous.jsonl) starts a fresh process, selects a source file and reads its content without pausing to sample prompt memory. The two samples have independent tails.

| Launch | Prompt, alpha.10 | Prompt, alpha.11 | Excerpt, alpha.10 | Excerpt, alpha.11 |
| --- | ---: | ---: | ---: | ---: |
| `bh` | 0.737 / 2.168 | 0.728 / 2.614 | 1.689 / 5.180 | 1.635 / 2.404 |
| `bh chat` | 0.700 / 1.819 | 0.757 / 2.194 | 1.737 / 4.382 | 1.602 / 3.716 |
| `bh tui` | 0.698 / 2.355 | 0.763 / 2.395 | 1.709 / 3.033 | 1.663 / 4.090 |

The default prompt used **1,836 KiB of proportional set size** (PSS). The 56 KiB increase over alpha.10 came from file-backed pages. Median anonymous PSS stayed at 68 KiB. After a default preview median PSS grew to 2,840 KiB, compared with 2,716 KiB in the control. All three prompt p95s increased. The results give no basis for a general speedup claim.

## Typing

The [composer trial](typing.json) checks first input, appending, backspace, retyping and clearing before exiting. There were 100 pairs per size after one warm-up. This trial compares the alpha.11 composer to the earlier [alpha.9](../../alpha9/platforms/README.md) editor. The launch and memory protocol differs from the one above. Values below cover alpha.11 only, in median / p95 milliseconds.

| Columns × rows | Prompt | First key | Append | Retype |
| --- | ---: | ---: | ---: | ---: |
| 80 × 24 | 0.697 / 1.534 | 0.093 / 0.329 | 0.074 / 0.368 | 0.056 / 0.191 |
| 120 × 30 | 0.681 / 1.351 | 0.117 / 0.683 | 0.075 / 0.347 | 0.056 / 0.239 |
| 40 × 12 | 0.683 / 1.341 | 0.092 / 0.329 | 0.070 / 0.340 | 0.055 / 0.286 |

## Repeated reads

A [single open terminal](residency.jsonl) requested the last 192 lines of a 4 MiB source file. After five warm-ups, 100 reads took 3.059 ms at the median and 3.690 ms at p95. An edit to the last line kept the file size constant. Bolt returned the changed text. Prompt PSS rose from 3,096 to 3,168 KiB. All 72 KiB of growth was anonymous. File descriptors and thread counts stayed flat.

A [separate series](churn.jsonl) requested three pages per controller for 100 rounds after warm-up. The ten processes shared file-backed pages. PSS apportions shared memory among the processes that map it.

| Open terminals | Total PSS before | Total PSS after | Largest individual increase | Extra descriptors | p95 per round |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3,584 KiB | 3,680 KiB | 96 KiB | 0 | 14.480 ms |
| 10 | 5,086 KiB | 6,050 KiB | 103 KiB | 0 | 58.128 ms |

These short trials cover the terminal process. Guests, model workers and long-term retention require their own measurements.

## Editing while another writer floods the terminal

In the [pressure test](flood.jsonl), a second process wrote 500 MiB to the same pseudo-terminal during each trial. The terminal stayed open for a warm-up and 100 measured rounds. Each round checked a scripted local answer, cancelled another request with output paused and edited the recovered draft. The driver checked the stream and 202 receipts including warm-up. This measures contention at the terminal. The competing bytes bypass Bolt's own tool reader.

| Interval | Median ms | p95 ms | Maximum ms |
| --- | ---: | ---: | ---: |
| Key to echo with cursor placed | 0.263 | 0.959 | 10.400 |
| Request submitted to visible answer | 21.649 | 55.740 | 105.484 |
| Peer sends reply to visible answer | 4.088 | 9.108 | 13.363 |
| `/stop` to peer disconnect during paused output | 13.841 | 16.884 | 20.386 |
| Resume output to restored draft | 0.513 | 1.363 | 19.008 |
| Key to echo after restoring the draft | 0.141 | 0.610 | 1.481 |

Every measured keystroke overlapped a competing output frame. Both p95 echo times met the 50 ms target. The [peer interval](../../../docs/FLOOD_CHAT.md) includes a complete scripted answer. Live first-token latency and screen paint remain unmeasured. The controller’s active PSS was 6,292 KiB at p50 and p95. Across the run its idle PSS increased by 28 KiB, with no extra threads or open descriptors. The separate test driver and scripted peer peaked at 22,114 and 20,497 KiB of sampled PSS respectively. Those peaks need not coincide.

## Two output pipes from the same task

A separate [synthetic compatibility client](duplex.json) sent one 500 MiB line on stderr during an explicit read-only task. Bolt received the answer. The diagnostic classification was withheld after a restricted marker at the end, including the earlier assertion. In 100 observations within that single task, the terminal's cooked echo took 34 µs median and 179 µs p95. Sampled controller PSS at those points was 2,078 / 2,098 KiB. These measurements exclude the producer and kernel buffers. They do not measure active editing or screen paint.

In a second task the client filled stdout and stderr with 500 MiB each. Bolt drained both. Missing bytes from the required protocol left one effect unresolved and prevented further work. Each process exited after the observation. No account, billing or real provider was involved.

An older driver used plain chat and waited for an answer after the fixture proposed an edit. That setup timed out. The [current driver](../../../scripts/check_duplex11.py) uses `/ask` and checks terminal settings during every echo. Two smaller 32 MiB setup trials completed before the recorded run on CPUs 2–3. Use `python3 -EsB scripts/check_duplex11.py --audit evidence/alpha11/interactive/duplex.json` for an offline replay.

## Resume and recovery

The [recovery trial](recovery.json) covers two synthetic histories. Each operation used one warm-up and 100 fresh processes. The driver tested editing and clearing the prompt after timing ended.

| Operation | Median ms | p95 ms | Starting p95 target |
| --- | ---: | ---: | ---: |
| First ten entries from 10,000 sessions | 31.322 | 44.746 | Under 50 ms |
| Editable prompt after 5,000 turns | 3.160 | 4.730 | Under 150 ms |
| Latest state and twelve references | 4.115 | 6.500 | Measured separately |
| Replay all 5,000 task journals | 591.114 | 773.984 | Measured separately |

Setup took 149.78 seconds. The measurements took 66.87 seconds. The checkpoint was 240,072 bytes. The histories matched before and after measurement. All 13 extra controls matched. Damage in an earlier task stopped full replay even when the last task remained readable.

The wrapper initially compared the combined progress log and JSON output against JSON alone. The 14 setup messages account for the difference. The original JSON result matched the independent audit byte for byte. All 100 trials for each operation are retained.

## Recheck the observations

From the source root with Python 3.11 or newer, run the following. The [release check](../../../scripts/check_release11.py) compares the driver and controller identities, replays each observation and validates the completion records without starting another trial.

```sh
d=evidence/alpha11/interactive
python3 -EsB scripts/check_release11.py --interactive "$d" --stress "$d" \
  --require interactive --require stress
```

# The terminal you type into

28 December 2026 · Linux x86-64 · [Release records](../platforms/README.md) · [Test method](../../../docs/RELEASE10_CHECKS.md)

**The default prompt appeared in 0.790 ms at the median and 1.565 ms at p95.** The Linux controller used 1,780 KiB of proportional resident memory (PSS) at the median. This is one machine with warm files. Times end at a pseudoterminal reader. Display refresh, network and model latency are outside these numbers.

The trial used the unsigned checkpoint executable from `d893691`. The control was [alpha.9](../../alpha9/platforms/builds.jsonl) from `f0a380a`. The [other alpha.10 development run](../terminal/README.md) used a different binary. Run the verification command below before combining data.

## Reopen an existing chat

Each cell below measures a new process after warm-up. The [raw report](recovery.json) includes 100 trials for each operation, startup, output fingerprints, CPU counters and a separate fixture setup time. The [protocol and controls](../../../docs/RECOVERY10.md) distinguish a historical checkpoint from the full audit. Reopening never restores model state or a permission.

| Operation | Median ms | p95 ms | PRD p95 target |
| --- | ---: | ---: | ---: |
| First ten rows from 10,000 sessions | 22.083 | 33.375 | Under 50 ms |
| Editable prompt after 5,000 turns | 3.001 | 6.127 | Under 150 ms |
| Latest state and last twelve references | 3.337 | 5.217 | Report separately |
| Full replay of 5,000 task journals | 538.903 | 684.726 | Report separately |

Preparing the two synthetic histories took 109.33 seconds, including 25,001 CLI launches. The timed trials took another 58.27 seconds. The checkpoint was 240,072 bytes. Each prompt accepted a key and a clear operation after the recorded endpoint. All 13 additional controls matched. A damaged early journal stopped full replay while a valid latest task remained independently readable. Both histories were checked before and after measurement.

## Launch and first read

Each row has 100 pairs per condition after warm-up, with eight copies of each executable. [First prompt](welcome.jsonl) includes the final cursor move. [First file preview](continuous.jsonl) is a separate continuous measurement from launch through selecting the fixture and seeing a checked file excerpt. It does not stop to collect memory at the prompt. Values are nearest-rank median / p95 milliseconds.

| Launch | First prompt, alpha.9 | First prompt, alpha.10 | First file preview, alpha.9 | First file preview, alpha.10 |
| --- | ---: | ---: | ---: | ---: |
| `bh` | 0.668 / 2.051 | 0.790 / 1.565 | 1.501 / 3.815 | 1.573 / 3.002 |
| `bh chat` | 0.676 / 1.476 | 0.778 / 1.441 | 1.589 / 3.479 | 1.672 / 3.645 |
| `bh tui` | 0.708 / 1.556 | 0.782 / 1.600 | 1.504 / 3.205 | 1.617 / 3.080 |

The new default took 0.122 ms more at p50. It had a lower p95 in this run. All three paths used more memory at the prompt. The median process PSS went from 1,072 to 1,780 KiB. File-backed pages accounted for 696 KiB of the 708 KiB difference. Anonymous PSS increased by 12 KiB. A [separate page probe](../../../experiments/terminal/preview-pages/README.md) traced 684 KiB of the increase to executable pages. This is a difference at startup, separate from retained growth after work.

| Median at the default prompt | Alpha.9, KiB | Alpha.10, KiB |
| --- | ---: | ---: |
| PSS | 1,072 | 1,780 |
| File-backed PSS | 1,016 | 1,712 |
| Anonymous PSS | 56 | 68 |
| Executable mapping PSS, included above | 450 | 1,134 |

A [separate layout trial](../../../experiments/terminal/prompt-layout/README.md#follow-up-through-the-first-file-read) reduced median prompt PSS to 876 KiB and first-preview PSS to 1,488 KiB. Its default preview was slower at p95. The release keeps the original layout.

## Typing

The [typing test](typing.json) starts fresh processes in 100 pairs for each terminal size. It sends the first key, appends, erases, retypes, clears, then exits. No task runs. The launch samples here use a different terminal and binary placement protocol from the table above. Values show median / p95 milliseconds for alpha.10.

| Columns × rows | Ready | First key | Append | Retype |
| --- | ---: | ---: | ---: | ---: |
| 80 × 24 | 0.700 / 1.462 | 0.102 / 0.488 | 0.068 / 0.360 | 0.059 / 0.364 |
| 120 × 30 | 0.728 / 2.074 | 0.107 / 0.386 | 0.078 / 0.545 | 0.057 / 0.211 |
| 40 × 12 | 0.698 / 1.431 | 0.099 / 0.345 | 0.073 / 0.253 | 0.056 / 0.287 |

## Typing under output pressure

The [pressure recording](flood.jsonl) includes one excluded warm-up and **100 complete 500 MiB floods** on the same terminal. A separate writer contended with Bolt for the PTY. The controller never read the 500 MiB stream. This measures its editor, answer display and recovery while writing to a busy or stopped terminal. A real tool sending data *through* Bolt is a separate workload.

| Interval | Median ms | p95 ms | Maximum ms |
| --- | ---: | ---: | ---: |
| First key through complete cursor placement | 0.316 | 1.223 | 28.056 |
| Local scripted peer sends answer through complete visible reply | 4.362 | 7.518 | 11.112 |
| Submit `/stop` while output is paused through peer disconnect | 13.594 | 18.120 | 42.863 |
| Resume terminal output through restored draft | 0.503 | 2.485 | 14.439 |
| Type in that draft through visible glyph | 0.143 | 0.440 | 2.182 |

The raw editor was active for both key probes. All 202 receipts including warm-up matched, with one cited answer and one cancellation per flood. Every typing interval overlapped at least one other writer frame. Median active PSS was 6,276 KiB and p95 was 6,348 KiB. Idle PSS changed by −56 KiB over the measured rounds, including +28 KiB of anonymous PSS. File descriptor and thread counts returned to their starting values. Driver PSS peaked at 22,587 KiB and scripted peer PSS at 20,482 KiB. No diagnostic threshold fired.

The [protocol](../../../docs/FLOOD_CHAT.md) uses 2 KiB numbered frames and checks their order and contents. P95 key-to-echo met the 50 ms target. The peer interval includes transport and a complete scripted reply. Timing from the first model chunk to screen paint remains unmeasured. The trials share one process, so timings can be correlated.

## Repeated reads

The [residency test](residency.jsonl) read a 12 KiB excerpt at the end of a 4 MiB source file. After the timed series it changed the last line, preserved file size and verified the new text. At p50 / p95 the view took 3.391 / 4.743 ms. The next edit reached the PTY reader in 0.068 / 0.253 ms. After 100 more reads, PSS rose from 3,040 to 3,112 KiB. The process retained no extra threads or file descriptors.

The separate [one- and ten-controller trial](churn.jsonl) issued 100 rounds of three-page reads per controller. PSS grew by 96 KiB in the single terminal. Across ten terminals, combined PSS grew from 5,034 to 5,991 KiB with 102 KiB the largest per-terminal increase. PSS divides shared resident pages among their mappings. These process measurements exclude models, guests, file cache outside the mappings and test drivers.

## Reproduce the checks

One Intel Xeon Platinum 8573C host, Linux 6.18.64, four CPUs of quota, 16 GiB memory limit, Python 3.12.14. A separate long-run test kept ten terminals open and woke them every two minutes. The measurement executable had its own copy so the long-run terminals did not share its executable pages. Host scheduling and memory pressure can change these figures. No account or remote provider was used.

```sh
d=evidence/alpha10/interactive
python3 -EsB scripts/check_release10.py \
  --welcome "$d/welcome.jsonl" --continuous "$d/continuous.jsonl" \
  --typing "$d/typing.json" --residency "$d/residency.jsonl" --churn "$d/churn.jsonl" \
  --recovery "$d/recovery.json" --flood "$d/flood.jsonl" \
  --require inputs welcome continuous typing residency churn recovery flood
```

The [first output-pressure capture](../../development/terminal/alpha10-incomplete.jsonl) stopped on the 29th measured flood. The warm-up and 28 complete rounds contained 58 checked receipts. The next pressure frame did not match the expected numbered redraw. The terminal failure record preserves the digest of the valid prefix. No percentiles here use any of those rows.

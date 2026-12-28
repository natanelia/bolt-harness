# Can the same prompt use fewer executable pages?

The [alpha.10 prompt measurement](../../../evidence/alpha10/interactive/README.md) showed 708 KiB higher median PSS than alpha.9. The [page probe](../preview-pages/README.md) attributed 684 KiB of that difference to executable pages. This Linux x86-64 experiment tests whether grouping code that actually runs before the editor is ready can recover that space. It leaves the release and every installed copy alone.

## Question and controls

Start with the Linux musl checkpoint build from `d893691`, SHA-256 `486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10`. The primary observation is PSS at the complete default `bh` editor. Also measure anonymous and file-backed PSS, the first file preview, first-prompt time and continuous launch through preview. Exercise explicit `bh chat` and `bh tui` as transfer cases. All paths must return the same terminal bytes, including the final cursor position, read scope, task limit, warning and exact contents of the selected source.

First use an instrumented run only to identify candidate linker inputs. Neither its timing nor its memory can represent a native terminal. A link with exact symbol names is a diagnostic. A usable layout should survive a fresh build and changes to function addresses or crate hashes. Avoid teaching a release linker specific addresses from a single task.

For each selected build use 100 balanced pairs per invocation after warm-up. Each arm has eight separate executable copies and runs in a fresh PTY. Only the prompt capture samples memory at the intermediate screen. The continuous trace must reach the first checked file preview without that pause. Compare medians, p95 values and paired observations. A 15% reduction in median prompt PSS is a reason to investigate. Check regressions above 5% on the other paths before recommending a change. The [PRD](../../../docs/PRD.md#11-release-criteria-and-build-order) requires further evidence to promote any default.

## Run on Linux

Set `CONTROL` and `TRIAL` to the two trusted executables. Use an existing private folder for `RUN`. Run the commands from the root of this repository.

```sh
lab=experiments/terminal/prompt-layout
python3 -ISB -m unittest discover -s "$lab"
python3 -ISB "$lab/pair.py" "$CONTROL" "$TRIAL" --cycles 100 --out "$RUN/prompt.jsonl"
python3 -ISB "$lab/pair.py" "$CONTROL" "$TRIAL" --cycles 100 --continuous --out "$RUN/wall.jsonl"
python3 -ISB "$lab/pair.py" --audit "$RUN/prompt.jsonl"
python3 -ISB "$lab/pair.py" --continuous --audit "$RUN/wall.jsonl"
```

The wrapper uses a private instance of the [original driver](../../../scripts/bench_welcome.py) and [alpha.10 screen definitions](../../../scripts/bench_welcome10.py). Each file names both binaries, the experiment, the launch driver and the terminal fixture. Replay checks those protocol identities, the control digest, warm-ups, ordered observations, expected transcript digests, measurements and closure. It can detect inconsistent recordings. It cannot certify authorship or semantic equivalence outside the measured path.

## Result on a fresh Linux build

The [trial patch](packed.patch) groups the editor, the standard library routines it uses and the musl entry path before command-line parsing. It reduced the median memory at the usable prompt by **904 KiB**. The candidate had lower prompt PSS and lower preview PSS in **every one of 300 pairs**. The full path to a checked read was faster in 171 of 300 continuous pairs. The packaged alpha.10 executable is the control.

| Measurement | Control p50 / p95 | Trial p50 / p95 | Trial lower | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| Prompt PSS, KiB · each form | 1,780 / 1,784 | 876 / 880 | 300/300 | 0.492–0.493 |
| Preview PSS, KiB · each form | 2,716 / 2,780 | 2,368 / 2,432 | 300/300 | 0.872–0.873 |
| `bh` to prompt, ms | 0.663 / 1.245 | 0.624 / 1.035 | 57/100 | 0.939 |
| `bh` to preview, ms | 1.620 / 4.241 | 1.518 / 2.646 | 59/100 | 0.954 |
| `bh chat` to preview, ms | 1.614 / 3.019 | 1.514 / 2.620 | 58/100 | 0.944 |
| `bh tui` to preview, ms | 1.587 / 3.061 | 1.526 / 2.712 | 54/100 | 0.982 |

The [sampled run](packed-prompt.jsonl) shows median anonymous PSS unchanged at 68 KiB. The change came from file-backed pages. The executable mapping fell from 1,134 to 232 KiB at the prompt. A [separate attribution probe](pages.json) put those 232 KiB in editor code (204), neighboring argument code (24) and a section boundary (4). Its historical control is alpha.9. See the [probe limitations](../preview-pages/README.md) for the distinction between mapped, resident and executed code.

Time columns come from the [uninterrupted run](packed-wall.jsonl). The individual `/read` step got slower by 11–24 µs at the median across the three forms. The sampled run's p95 startup rose from 1.250 to 1.378 ms on `bh` and 1.502 to 2.220 ms on `bh chat`. The continuous run did not reproduce those two tail increases. Check the first command and repeat the measurement before choosing a default. There is no timing claim for other machines or model calls.

Linux 6.18.64, Xeon Platinum 8573C, four CPUs of quota, affinity 0–3. Warm filesystem, one warm-up pair for each form, a fresh process per launch and a checked unchanged home directory. An independent ten-terminal soak ran in the background. The fixtures used separate executable copies. Each capture records the load, memory, CPU counters and executable identities. The two streams use separate project roots with identical source bytes. Reported percentiles are nearest rank per form.

### Reproduce the candidate

The initial profile used QEMU user-mode block tracing on the synthetic empty project. Mapping the 1,804 unique block starts to the matching LLD link map located 162 input sections. An exploratory link used exact section names. The checked patch replaces those with patterns for related functions, avoiding per-build symbol hashes and fixed addresses. Its timed build used the normal release link, fresh from the pinned source with the layout patch. The trace and exploratory links contributed no timing samples.

Use a separate checkout of `d893691`, apply this one patch, then rebuild the Linux musl [checkpoint target](../../../docs/BUILD.md#reproduce-the-cross-build) with the recorded toolchain. Keep the original executable and its receipts separate. The measured candidate SHA-256 is `b7aa1ce67c84043e0949718698dd0cdf10145b1ed05f02d3852361fb0e998a69`. Replay the observations from the current repository with these commands.

```sh
lab=experiments/terminal/prompt-layout
python3 -ISB "$lab/report.py"
python3 -ISB "$lab/../preview-pages/observe.py" --audit "$lab/pages.json" \
  --variant-sha b7aa1ce67c84043e0949718698dd0cdf10145b1ed05f02d3852361fb0e998a69
```

## Follow-up through the first file read

The [second layout](reader.patch) keeps the initial command parser, scope checks, file reader and output worker near the editor. It replaces the first patch. Apply only one to the same clean source. A new full compile produced SHA-256 `2d70fd726d2afdebca60ba127f8bc3c98122b151f10e85dca3b7bc5eb26942b6`.

The [memory capture](reader-prompt.jsonl) covered 300 pairs per form on the same Linux host and fixture. All **900** pairs used less memory at both screens. Median prompt PSS remained 876 KiB versus 1,780 on the release. Median preview PSS fell to **1,488 KiB** versus 2,716 on the release, a 45.2% reduction. The p95 values at preview were 1,492 and 2,780 KiB. A [separate page probe](reader-pages.json) located 808 KiB in the candidate's executable mapping at that screen, down from 2,030 KiB on the release. The largest reductions are in clean file-backed pages that Linux can reclaim.

| [Continuous path](reader-wall.jsonl) | Release p50 / p95, ms | Candidate p50 / p95, ms | Candidate faster | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| `bh` to prompt | 0.648 / 1.483 | 0.611 / 1.699 | 175/300 | 0.935 |
| `bh` read selection step | 0.183 / 0.575 | 0.168 / 0.498 | 171/300 | 0.916 |
| `bh` file preview step | 0.671 / 1.219 | 0.656 / 1.518 | 154/300 | 0.979 |
| `bh` to complete preview | 1.596 / 2.983 | 1.509 / 3.442 | 168/300 | 0.965 |
| `bh chat` to complete preview | 1.581 / 3.247 | 1.536 / 3.333 | 171/300 | 0.944 |
| `bh tui` to complete preview | 1.549 / 3.686 | 1.481 / 3.048 | 169/300 | 0.958 |

The two middle steps on `bh` measure only the interval from submission to the next complete prompt. The full measurement spans launch through preview and includes the selection. Quantiles from different intervals cannot be added.

**Decision.** Retain this as a Linux build experiment. The `/read` regression at the median disappeared in this sample. The default form reached the preview 0.459 ms slower at p95, a 15.4% increase that exceeds the investigation threshold. Recheck tails across independent runs, larger files and system load. Inputs here were warm and local. A terminal or login preference cannot establish model latency or a reduction in model memory.

```sh
lab=experiments/terminal/prompt-layout
python3 -ISB "$lab/report.py" --reader
python3 -ISB "$lab/../preview-pages/observe.py" --audit "$lab/reader-pages.json" \
  --variant-sha 2d70fd726d2afdebca60ba127f8bc3c98122b151f10e85dca3b7bc5eb26942b6
```

## Repeat the tail check

[Replay](repeat.py) the [four new terminal runs and transfer trials](followup/). For each invocation the table combines four fresh executions of the original 300-pair schedule. All executable copies, the original workload and the order seed are the same. Each pair compares the released alpha.10 build to the reader layout with the same input. Earlier development data stay separate.

| 1,200 warm pairs per invocation | Release p50 / p95, ms | Reader p50 / p95, ms | Reader faster |
| --- | ---: | ---: | ---: |
| Default through preview | 1.391 / 3.312 | 1.337 / 2.731 | 707 |
| Explicit chat through preview | 1.392 / 2.797 | 1.337 / 2.603 | 706 |
| Explicit TUI through preview | 1.399 / 2.657 | 1.340 / 2.658 | 715 |

The default reached the first prompt in 0.607 / 1.203 ms on release and 0.564 / 0.991 ms on the reader layout. The earlier tail regression did not repeat in the combined sample. The last run alone still had a 2.554 ms p95 through preview versus 2.344 ms in the release.

### Transfer to first reads in new processes

The [source driver](../../../scripts/bench_8192.py) measures a complete subprocess, including live recheck, against the same executable hashes. A generated tree contains 4 MiB divided among 8,192 or 1,024 files. A separate 32 MiB file exercises a full search and eight excerpts. All 100 measured rounds per workload followed one excluded warm-up. All answers and denials matched.

| Workload | Release p50 / p95, ms | Reader p50 / p95, ms | Median peak RSS, release to reader (KiB) |
| --- | ---: | ---: | ---: |
| 8,192 files | 117.999 / 164.23 | 119.294 / 157.689 | 3,328 to 2,780 |
| 1,024 files | 22.885 / 38.766 | 23.024 / 45.644 | 3,248 to 2,852 |
| 32 MiB search | 43.857 / 74.092 | 44.888 / 66.291 | 3,376 to 2,980 |
| 32 MiB excerpts | 38.434 / 63.693 | 36.125 / 52.126 | 3,512 to 2,988 |

The 1,024-file p95 was higher again across four fresh 100-pair executions (39.354 ms versus 34.729 ms). Their fixed shuffling seed put the reader directly after ripgrep within its round 156 times, the release 124 times. We ran eight more blocks of 100, reversing executable labels in blocks 1, 4, 6 and 7. Each build followed ripgrep 280 times. The median and p95 were 24.054 / 40.456 ms on the reader and 24.298 / 41.851 ms on the release. Three of the eight blocks still had higher p95 on the reader. This is consistent with a variable tail. The ordering counts alone do not identify a cause.

All repeats ran on the same Linux x86-64 Xeon 8573C, kernel 6.18.64, four logical CPUs, warm overlayfs, mostly idle soak sessions. The traces include host counters and ordering. Some independent development activity used the fifth logical CPU. Results describe repetitions on one host. Keep the layout experimental until more hosts, terminal workloads, platform checks and the release gate agree.

```sh
python3 -ISB experiments/terminal/prompt-layout/repeat.py
python3 -ISB -m unittest discover -s experiments/terminal/prompt-layout
```

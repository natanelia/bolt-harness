# Can a directory search use fewer buffers and workers?

This is an isolated experiment with the alpha.11 Linux controller from `364f5ec`. No result from these synthetic launches changes the default in Bolt. The [original search](../../../docs/SEARCH8192.md) spends most of its time opening and rechecking files. The previous [writer experiment](../dispatch/README.md) added another reader. Here the writer **replaces** one worker.

| Treatment | Background readers | Groups read by the calling thread | Allocated 64 KiB frames |
| --- | ---: | --- | ---: |
| Released `--parallel` | 3 | None | 6 |
| `compact` | 2 | Every third group | 3 |
| `pair` | 1 | Every second group | 2 |
| `buffered` | 2 | Every third group | 5 |

The quantities above exclude the scan state, metadata and thread stacks. They are reserved capacity, not measured memory. All four support an ordinary single-threaded control. Every request starts fresh, reads the entire selected tree twice and returns the same checked locations. The experiment keeps the memory admission threshold. It cannot establish a lower safe allowance.

## Before timing

1. [Reconstruct](prepare.py) three isolated builds from the frozen inputs. Match every input except [the reader](reader.patch) and record the exact configuration, fingerprint and Linux x86-64 musl executable digest. Use the release toolchain. Run formatting, Clippy and the scan tests on each distinct input.
2. Check serial equivalence through full and partial waves, both passes, fallback at each position and read errors. The [finite model](model/README.md) also exercises the writer acquiring its own permit, failure with replies in flight, cancellation and teardown.
3. Use a smoke launch to check the setup and all post-run controls. Resolve any failed setup before running the series. Do not join incomplete runs or choose treatments based on the smoke timings.

## Measurement plan

Measure all four builds in one series. The primary comparison is `compact --parallel` against released `--parallel` on **paired elapsed time**. Keep `pair` and `buffered` as secondary comparisons even if either wins. Also show each build's single-threaded result, Codex invoking four-worker ripgrep, and the direct ripgrep control. The latter tools return the same locations without Bolt's source checks.

Use the [same terminal, corpus and matching protocol](../dispatch/measure.py) on CPUs 0–3, an empty home and no inference or network services. Measure 100 rounds after one warm-up. Randomize all ten arms within each round using seed 325843. Report wall p50 and p95, same-round median ratios and wins. On Bolt include process CPU, post-response PSS and approximate process high-water RSS. Test fresh processes independently with [the paired process driver](fresh.py) and [the published workload and failure controls](../../../scripts/bench_parallel_search.py). It measures one ordinary release, all four parallel variants and direct ripgrep in each randomized round with seed 782391. Keep screen-to-answer timing separate from process startup. Exclude no outliers.

An apparent median gain is insufficient. Check tail latency, memory and CPU and repeat any promising result on fresh inputs. Do not promote on this workload alone. An overhead reduction on four synthetic literals does not establish faster agent work. Apply the [broader release criteria](../../../docs/PRD.md#11-release-criteria-and-build-order).

## Reproduction

Use an empty directory outside any source checkout as `RUN`. Set `BH` to the [release binary](../../../evidence/alpha11/platforms/README.md) and `CODEX` to the reference Codex executable. The driver checks binary identities and reads unsigned, local test evidence. Create all files as the owner with a private umask.

```sh
set -eu
umask 077
lab=$PWD/experiments/search/compact
python3 -ISB -m unittest discover -s "$lab"
for name in compact pair buffered
do
    python3 -ISB "$lab/prepare.py" "$name" --out "$RUN/src-$name"
    (
        cd "$RUN/src-$name"
        cargo fmt --all -- --check
        cargo clippy --offline --locked --features checkpoint --bin bh --tests -- -D warnings
        cargo test --offline --locked --features checkpoint --bin bh source::scan -- --test-threads=1
        cargo zigbuild --offline --locked --release --target x86_64-unknown-linux-musl --features checkpoint --bin bh
        cp target/x86_64-unknown-linux-musl/release/bh "$RUN/bh-$name"
    )
    python3 -ISB "$lab/prepare.py" "$name" --verify "$RUN/bh-$name"
done
```

Only repeat timings with the exact builds and drivers. The checks for each treatment include denied paths, changed sources, small CPU and memory allowances, fallback and complete output identity. Use a separate folder for a new experiment with different inputs.

```sh
taskset -c 0-3 python3 -ISB "$lab/compare_readers.py" --capture "$RUN/terminal.jsonl" \
    --release "$BH" --codex "$CODEX" --seed 325843 --rounds 100 \
    --reader compact 3 "$RUN/bh-compact" --reader pair 2 "$RUN/bh-pair" \
    --reader buffered 3 "$RUN/bh-buffered"
taskset -c 0-3 python3 -ISB "$lab/fresh.py" --capture "$RUN/process.jsonl" \
    --release "$BH" --builds "$RUN" --rounds 100
python3 -ISB "$lab/compare_readers.py" --audit "$RUN/terminal.jsonl"
python3 -ISB "$lab/fresh.py" --audit "$RUN/process.jsonl"
```

Use the same commands with `--rounds 1` and separate filenames for a smoke launch. In the fresh process report, `ordinary` is the default release. `release`, `compact`, `pair` and `buffered` use parallel reads. Process measurements include startup. Only the terminal study runs Codex.


## Results on 28 December 2026

**Keep the released implementation.** The primary change increased median paired time to the next prompt by **9.61%**. It won 36 of 100 rounds. Removing a spare frame saved memory in fresh processes while increasing median elapsed time. The buffered treatment showed a small advantage in the terminal that did not repeat in the separate process series. None of these changes earns promotion.

[Terminal samples](terminal.jsonl) · [Fresh process samples](process.jsonl) · [Build identities](builds.json) · [Plan and comparison code at `c0d0614`](compare_readers.py)

### Time to the next usable prompt

| Arm | Wall p50 / p95 ms | CPU p50 ms | PSS p50 KiB | Largest observed process HWM KiB | Wins vs Codex |
| --- | ---: | ---: | ---: | ---: | ---: |
| Release serial | 147.11 / 251.49 | 147.26 | 3,960 | 4,160 | 1 |
| Release parallel | 101.61 / 148.70 | 228.52 | 4,020 | 4,536 | 53 |
| Compact serial | 152.66 / 200.12 | 152.05 | 3,952 | 4,264 | 3 |
| Compact parallel | 105.30 / 172.88 | 209.00 | 4,028 | 4,388 | 37 |
| Pair serial | 152.99 / 212.11 | 152.60 | 3,952 | 4,288 | 5 |
| Pair parallel | 120.39 / 163.81 | 175.53 | 4,020 | 4,428 | 14 |
| Buffered serial | 148.17 / 195.23 | 147.93 | 3,952 | 4,172 | 4 |
| Buffered parallel | 98.43 / 141.61 | 212.61 | 4,028 | 4,584 | 55 |
| Codex running ripgrep | 94.82 / 142.11 | — | — | — | — |
| Direct ripgrep | 44.07 / 61.22 | — | — | — | 100 |

The paired median ratios to Codex were 1.583 for release serial, 0.993 for release parallel and 0.980 for buffered parallel. These are medians of pairwise ratios, which can give a different ordering from the marginal medians above. The parallel release was close to Codex in this series. The large difference between serial release p95 and the three experimental serial p95s is a reminder that tail measurements can vary even on the unchanged code path.

### Fresh processes on the same generated workload

| Arm | Wall p50 / p95 ms | CPU p50 ms | Peak RSS p50 / p95 KiB | Wins vs release parallel |
| --- | ---: | ---: | ---: | ---: |
| Release serial | 174.59 / 219.54 | 174.38 | 3,576 / 3,632 | 7 |
| Release parallel | 114.73 / 172.00 | 251.79 | 3,960 / 4,092 | — |
| Compact parallel | 120.77 / 160.22 | 227.31 | 3,640 / 3,648 | 38 |
| Pair parallel | 135.10 / 188.30 | 190.72 | 3,576 / 3,704 | 24 |
| Buffered parallel | 115.46 / 175.10 | 234.39 | 3,776 / 3,904 | 46 |
| Direct ripgrep | 48.20 / 74.00 | 125.17 | 6,016 / 6,016 | 97 |

Each row above has 100 measured observations. A fresh process still benefits from a warm filesystem. On the same four pinned CPUs, Intel Xeon Platinum 8573C, Linux 6.18.64, overlayfs and a four-CPU quota, no additional cgroup CPU throttling periods were recorded. This was a shared machine. Background terminal retention checks used another logical CPU under that quota. The traces include before and after load, pressure and CPU counters. PSS is sampled after a response. Linux process HWM is approximate. Neither includes another executable.

The Rust variants passed 25 scan tests apiece, formatting and Clippy. Each of the four Bolt binaries matched the expected 23 validation outcomes in each series. Codex CLI 0.172.0-alpha.2 and direct ripgrep 15.2.0 returned the same locations on the measured tree. Codex reported its PATH alias warning. Each search ran through the selected executable with no inference. No terminal or permission default was changed. These results do not measure time to solve a coding task.

To replay without launching any of the programs, run the two `--audit` commands above with `RUN=$lab`.

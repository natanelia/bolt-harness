# What costs time on the first directory search?

Compare two fresh processes built at `452db91`. One runs the ordinary serial command. The other has [ten timers](meter.patch) in its live scan. Both perform two complete walks. Four literals include three expected positions and one expected absence. Every run must match the known answers, tree identity, scope, counts and omissions. The timed version must also supply two distinct disjoint sets of measurements. A one-round dry run checked the recorder and is excluded.

Use 100 randomized pairs after a warm-up pair on each of two warm trees. Both have 4 MiB of generated UTF-8 source. One has 8,192 files, the other 1,024. Keep process startup, time until exit, CPU and approximate peak RSS in both arms. Use the ordinary build as the user-facing time reference. Use the experimental build only to rank contributions and estimate the perturbation from instrumentation. Check both p50 and p95. The measure is elapsed time on one CPU, with no isolation from host contention.

The experiment groups work by location. Open includes a clock check, path type, size, mode, link, descriptor and initial identity checks. Header covers digest preparation. Read includes deadline checks and reading exact bytes. Hash covers content digest updates. Screen includes UTF-8 validation and disclosure checks. Matches includes line processing and extracting the returned locations. End includes a separate EOF read and both descriptor and name checks. Close drops the handle. Path includes validating the leaf and screening the display name. List includes enumeration, filtering, alias checks and sorting.

Timing overhead is included in the measured groups. Some work, including root acquisition and final formatting, lies outside them. The directory timer is specific to these flat trees. Medians of individual components need not sum to the median elapsed time.

## Repeat

Extract the [build inputs](../../../scripts/build_matrix.py) for the same revision into each of two fresh source trees. Apply `meter.patch` to the second tree. Use independent build directories, the [pinned toolchain](../../../docs/BUILD.md), one build job per copy, and `cargo zigbuild --locked --offline --release --features checkpoint --target x86_64-unknown-linux-musl --bin bh`. Then run these checks from the repository root. Use absolute paths for both binaries.

```sh
lab=experiments/search/first-pass
python3 -ISB -m unittest discover -s "$lab"
taskset -c 3 python3 -ISB "$lab/profile_scan.py" --usual "$CONTROL" --timed "$TIMED" --capture "$OUT"
python3 -ISB "$lab/profile_scan.py" --audit "$OUT"
```

## Loaded host

The [first recording](loaded.jsonl) ran on CPU 3 of a Xeon Platinum 8573C under Linux 6.18.64 with a four-CPU quota. The fixture lived on warm overlayfs. A local model used two other CPUs. Some trials overlapped a Rust build and brief terminal churn. The cgroup recorded 22 throttled periods. These are diagnostic timings under that load. The estimates below include 100 measured pairs per directory size.

| Files | Ordinary wall p50 / p95 ms | Timed wall p50 / p95 ms | Paired wall ratio p50 | Ordinary CPU p50 / p95 ms | Ordinary peak RSS p50 KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 8,192 | 217.186 / 373.864 | 223.595 / 396.599 | 1.090 | 216.718 / 368.778 | 3,536 |
| 1,024 | 30.781 / 47.087 | 33.046 / 51.682 | 1.069 | 30.547 / 46.750 | 3,408 |

The same byte count took substantially longer when split over more files. Opening and checking each leaf dominates the larger directory. Accelerating only the string matcher would leave most time untouched. The probe itself changes timing appreciably. Recheck on a quieter host before ranking alternatives.

| Median share of both timed walks together | 8,192 | 1,024 |
| --- | ---: | ---: |
| Open, read, end and close | 76.90% | 51.62% |
| Open alone | 38.50% | 23.71% |
| List and order names | 6.95% | 5.11% |
| Screen and match | 2.92% | 10.49% |
| Match alone | 1.56% | 5.37% |

The [share calculator](shares.py) divides each group's time by the sum of both pass durations within a trial before taking the median. The two “alone” rows are subsets of the corresponding groups. The file group includes the deadline checks in its code regions. Use the full script for individual p50 and p95 observations including hash and path work.

```sh
lab=experiments/search/first-pass
python3 -ISB "$lab/shares.py" "$lab/loaded.jsonl"
```

## After local inference stopped

The [second recording](quiet.jsonl) uses the same hardware, executables, checks, warm-up and 100 pairs per size. The local model and compiler were idle. Periodic terminal churn continued. The cgroup reported zero throttled periods. The host remained shared.

| Files | Ordinary wall p50 / p95 ms | Timed wall p50 / p95 ms | Paired wall ratio p50 | Ordinary CPU p50 / p95 ms | Ordinary peak RSS p50 KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 8,192 | 149.994 / 388.018 | 160.490 / 277.524 | 1.068 | 149.244 / 280.629 | 3,536 |
| 1,024 | 29.242 / 54.287 | 29.766 / 61.478 | 1.039 | 29.011 / 53.256 | 3,408 |

For 8,192 files the median open/read/end/close share was **77.85%**, including 37.93% for opening. Listing took 6.68%, screening and matching 2.72% and matching alone 1.52%. For 1,024 files these were 48.10%, 21.18%, 5.21%, 10.25% and 5.03%. The ranking survived the change in host load. Tail latency varied substantially. These recordings cannot isolate the impact of hardware contention or compare one harness with another.

A first walk and a second walk both involve reopening the entire tree. A better next candidate for repeated searches is to use the last complete identity in the same terminal as one side of the comparison. Keep a full current read and repeat it when the comparison changes. Do not cache excerpts or pass along the previous authority.

```sh
python3 -ISB experiments/search/first-pass/shares.py experiments/search/first-pass/quiet.jsonl
```

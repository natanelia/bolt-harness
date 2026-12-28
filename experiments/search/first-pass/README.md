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

# Searching 8,192 files and reading 32 MiB

**Keep the production reader unchanged.** The [serial prototype](../evidence/development/search8192/serial.patch) reduced the median paired time for 8,192 files by 7.1% in the first trial and 9.6% in a follow-up. The first trial's p95 rose 13.9%. Direct four-worker ripgrep finished first in all 200 pairs against the prototype on that tree. The long-read results changed direction across trials.

Neither study meets the [revision 3 promotion criteria](PRD.md). The median ratios exceed 0.85, the high-percentile results vary and both studies use one generated workload family. A [second prototype](../evidence/development/search8192/one-reader.patch) that handed pages from a scoped reader to the controller also failed its short preliminary comparison. Both patches are archived experiments.

## Complete results

Each time is p50 / p95 in milliseconds for a fresh process. A win means the serial prototype finished before the original Bolt build in the same randomized round. The ratio is the median of the 100 paired prototype times divided by the corresponding original times.

| Search or read | Bolt at `7b28124` | Serial prototype | Direct command | Wins · ratio |
| --- | ---: | ---: | ---: | ---: |
| [First trial, CPUs 0–4](../evidence/development/search8192/serial.jsonl) | | | | |
| 8,192 files × 512 B | 93.511 / 127.444 | 87.379 / 145.200 | 28.543 / 36.294 | 76 · 0.929 |
| 1,024 files × 4 KiB | 22.001 / 31.535 | 21.077 / 26.093 | 9.070 / 12.151 | 66 · 0.952 |
| 32 MiB search | 56.893 / 86.666 | 56.039 / 93.114 | 23.328 / 40.616 | 62 · 0.968 |
| 32 MiB excerpts | 43.842 / 86.510 | 45.136 / 73.520 | 39.848 / 59.640 | 47 · 1.010 |
| [Follow-up, CPUs 1–4](../evidence/development/search8192/serial-cpus-1-4.jsonl) | | | | |
| 8,192 files × 512 B | 93.760 / 196.048 | 85.551 / 160.282 | 30.719 / 41.543 | 68 · 0.904 |
| 1,024 files × 4 KiB | 20.969 / 38.439 | 20.295 / 33.524 | 9.671 / 15.155 | 62 · 0.966 |
| 32 MiB search | 53.173 / 162.684 | 49.947 / 113.639 | 22.411 / 49.166 | 61 · 0.944 |
| 32 MiB excerpts | 39.903 / 126.880 | 38.314 / 127.586 | 35.345 / 74.237 | 61 · 0.963 |

The search control is ripgrep 15.2.0 from the installed Codex distribution, with four workers and fixed strings. The excerpt control is GNU sed 4.9. The driver runs these commands directly on explicit generated paths. The Codex command executor could not access the private tmpfs fixture in this environment. That comparison is unavailable. The [earlier terminal trial](../evidence/alpha9/files/README.md) used a different build and execution path. These measurements cover local file operations only.

## CPU and peak memory

Each cell gives median child CPU milliseconds / median peak RSS in KiB for the first trial. The [launcher](../scripts/measure_child.cpp) uses Linux `wait4` to measure the child from fork through exit. RSS counts shared resident pages in full. These counters exclude the launcher, file cache outside the process, other processes and any model.

| Input | Original Bolt | Serial prototype | Direct command |
| --- | ---: | ---: | ---: |
| 8,192 files | 93.422 / 4,932 | 87.150 / 4,788 | 65.303 / 6,272 |
| 1,024 files | 21.833 / 4,932 | 20.936 / 4,788 | 13.201 / 3,584 |
| 32 MiB search | 56.668 / 5,060 | 55.109 / 5,044 | 23.143 / 34,944 |
| 32 MiB excerpts | 43.438 / 5,060 | 44.847 / 4,916 | 39.395 / 896 |

The [nine-round pilot](../evidence/development/search8192/one-reader-pilot.jsonl) of the scoped reader ran under competing load. On the 8,192-file tree its median time was 126.15 ms against 113.63 ms for the original, with 122.905 ms against 105.876 ms of median CPU. This was a screening experiment. Its measurements are separate from both 100-pair trials.

## What the experiments changed

- The serial prototype uses descriptor-relative Linux metadata operations on short regular directory leaves. It compares device, inode, mode, link count, length, modification time and change time before and after reading. It retains the independent EOF check, second walk and revision encoding. The root directory walker borrows each name until a hit needs a copy.
- The serial reader also keeps the overlap for UTF-8 and literal matching outside each fresh 64 KiB read. This gives the large-file digest full aligned blocks. It costs up to 262 extra bytes of buffer capacity.
- The scoped reader trial overlaps ordered file I/O with screening, hashing and matching on two reusable 64 KiB pages. One reader charges the actual file lengths in directory order before reading. No index, retained file contents, provider calls or project execution are used.

## What the checks cover

The [four literals](../scripts/bench_find_all.py) match the first, last and middle lines plus an absent term. Each source line is 64 bytes. Both Bolt builds must agree on the entire answer, including the order of hits, excerpts, truncation, omissions, full revision and byte offsets. Ripgrep must return the same matches, paths, line numbers and byte offsets after sorting. The [excerpt task](../scripts/bench_ranges.py) requests eight groups of four lines across a 32 MiB file. The driver compares all 2,048 output bytes. Bolt additionally screens the source and reopens the selection to recheck identity and content.

After timing the 8,192-file tree, the driver compares both builds on 16 controls including dense and absent hits, overlapping literals, UTF-8 offsets, changed data and mode, replaced objects, aliases, links, a FIFO, invalid text, a disclosure marker, and the 64 KiB boundary. Restoring the original file must restore its prior pin. Both the [serial](../evidence/development/search8192/serial-safety.json) and [scoped reader](../evidence/development/search8192/one-reader-safety.json) builds also passed 42 [portability and safety checks](../scripts/check_port_safety.py).

## Reproduce

Linux x86-64, kernel 6.18.64, Intel Xeon Platinum 8573C, four-CPU cgroup quota, shared host, Python 3.12.14, Rust 1.100.1. Each condition used one warm-up per arm, then randomized order with seed 782391. Results include process startup and command output, excluding generation and the driver's independent validation. No cold disk, Apple Silicon, model or human review measurement is available. The second trial limited the same three processes to CPUs 1–4 after the variable tail latency in the first. Ambient load and cgroup counters are in the raw files.

From the current repository root, audit the saved series without invoking any measured binary.

```sh
E=evidence/development/search8192
python3 -ISB scripts/bench_8192.py --audit "$E/serial.jsonl"
python3 -ISB scripts/bench_8192.py --audit "$E/serial-cpus-1-4.jsonl"
python3 -ISB scripts/bench_8192.py --audit "$E/one-reader-pilot.jsonl"
```

The audit checks the driver and launcher digests, generated fixture content, timing order, counters, revision consistency and recorded control outcomes. Run fresh measurements to verify tool behavior.

For a fresh trial, build from separate clean copies of `7b28124f69b64c1e392ce51957f08ae2bb48edfa`. Leave the control intact. Apply exactly one patch to the other copy with `git apply /absolute/path/to/serial.patch` or `git apply /absolute/path/to/one-reader.patch`. Both patches were replayed against that base and compared byte-for-byte with the measured scanner sources. Use the following build settings for both copies.

```sh
CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 \
CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=1 cargo build --release --offline --locked --bin bh
```

From the current repository root, set `OLD` and `NEW` to the absolute paths of the resulting binaries and `TMPDIR` to a private executable tmpfs directory. Use Python 3.11 or newer, g++, GNU sed and ripgrep. The driver selects the first `rg` and `sed` on `/usr/local/bin:/usr/bin:/bin`. Check the binary digests in the saved header.

```sh
python3 -ISB scripts/bench_8192.py --control "$OLD" --bolt "$NEW" --cycles 100 --out fresh.jsonl
taskset -c 1-4 python3 -ISB scripts/bench_8192.py --control "$OLD" --bolt "$NEW" --cycles 100 --out pinned.jsonl
python3 -EsB scripts/check_port_safety.py "$NEW" fresh-safety.json
```

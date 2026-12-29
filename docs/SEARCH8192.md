# Searching 8,192 files and reading 32 MiB

## Alpha.13 development build

Start with `/context .`. Choose one of these commands depending on the kind of answer you need.

| Terminal command | What the answer means | Median / p95 on 8,192 files |
| --- | --- | ---: |
| `/find-all --live ["tax","rate"]` | Screened live matches in one pass. No pin or reusable selection. | 28.35 / 40.09 ms |
| `/find-all --parallel ["tax","rate"]` | Checked matches with a revision. First lookup reads the full tree twice. | 50.38 / 94.91 ms |
| Bare `rg -j4` | Literal match locations | 32.53 / 39.40 ms |

The [measured workload, raw samples, failure controls and limits](../experiments/search/readback/README.md) use four generated terms, warm Linux x86-64 storage and 100 trials per arm. Fresh-process live p95 still trails ripgrep. The commands above illustrate the syntax. Checked search remains the default. The alpha.12 downloads predate these changes.

## Alpha.12 terminal comparison

The [100 paired trials](../evidence/alpha12/files/README.md) used a generated tree of 8,192 small TypeScript files totaling 4 MiB. Each arm answered the same four queries with the file cache warm. The terminal was already open. The machine was shared with a separate client study. Absolute times across releases come from different runs.

| Four queries | Median ms | p95 ms | Earlier than Codex |
| --- | ---: | ---: | ---: |
| NymCode, one reader | 124.046 | 172.612 | 3 / 100 |
| NymCode, three readers | 70.458 | 134.246 | 50 / 100 |
| Codex and four ripgrep workers | 71.056 | 113.101 | — |
| Direct ripgrep, four workers | 31.750 | 57.576 | — |

The optional reader matched Codex on the median paired ratio to three decimal places. Codex had a shorter tail. NymCode screened and rechecked all files on both paths. Three readers finished before the default in 94 pairs. The [separate Sandboxed trial](../evidence/alpha12/folders/README.md) measures the local command on a neighboring folder and includes worker CPU time.

In the [excerpt trial](../evidence/alpha12/files/excerpts.jsonl), eight disjoint four-line ranges from a 32 MiB file took 41.675 / 57.277 ms on NymCode, 77.751 / 127.137 on Codex and 37.997 / 55.061 with direct `sed`. The separate [child memory trial](../evidence/alpha12/files/read-peak.jsonl) measured median peak RSS of 3,372 KiB on alpha.12 and 3,552 on its paired alpha.11 control. Each build won 50 of the 100 time comparisons.

## Alpha.11 terminal comparison

The default [grouped search](../evidence/alpha11/files/README.md) was faster at the median than the warm Codex command executor on five of six workloads. The 8,192-file tree remains the exception. Each arm had one warm-up and 100 measured rounds on the same 4 MiB tree.

| Four exact queries, 8,192 files | Median ms | p95 ms | Faster than Codex in paired rounds |
| --- | ---: | ---: | ---: |
| NymCode grouped, default | 124.848 | 188.835 | 8 / 100 |
| NymCode with three concurrent readers | 80.294 | 134.097 | 60 / 100 |
| Codex with four ripgrep workers | 83.594 | 149.359 | — |
| Direct ripgrep, four workers | 35.721 | 54.052 | — |

The paired median ratio of parallel NymCode to Codex was 0.963. NymCode’s three readers finished first against direct ripgrep in two rounds. All three routes returned the same requested locations. NymCode also screened and rechecked the selected source. Its median proportional memory at the next prompt was 3.953 MiB with either reader. This series did not measure worker CPU or peak memory. The trial supports keeping the option available. It does not establish a consistently faster default.

For eight excerpts from a single 32 MiB file, elapsed time was 44.646 / 63.239 ms with NymCode, 81.727 / 131.825 ms with warm Codex and 39.058 / 59.124 ms with direct `sed`. NymCode finished earlier than Codex in 98 of 100 pairs. A separate process-level run measured median peak RSS of 3,576 KiB, up 76 KiB from alpha.10.

In a [separate sibling-folder experiment](../experiments/search/folder/README.md#follow-up-with-activity-checks) a second search with a previous comparison and an activity check took 76.678 ms at the median. Two complete walks took 129.597 ms. This benefit requires an earlier complete scan in the same terminal.

In a [new 100-round series](../experiments/search/compact/README.md#results-on-28-december-2026) the released parallel reader finished earlier than Codex 53 times and the default serial reader once. Giving the calling thread its own file group reduced CPU use, but the primary experiment took 9.6% longer in the terminal than the released parallel option on the paired median. Reducing buffers cut median fresh-process peak RSS from 3,960 to 3,640 KiB. The buffered alternative failed to repeat its small terminal gain in fresh processes. The released search is unchanged.

## Earlier alpha.11 source builds · Search, open, search again

On a warm tree, the [second search](../experiments/search/navigation/README.md#independent-repeat) fell from 119.23 to 62.32 ms at the median. After `/view`, NymCode can compare one new complete scan with a previously checked directory. It still reads every eligible file. A difference requires another pass.

Across 100 paired rounds, the whole sequence took 183.07 / 273.08 ms (p50 / p95) by default, 102.03 / 164.25 with the optional readers and 182.67 / 322.28 through the warm Codex executor. Direct shell utilities took 68.89 / 114.55. The first serial search still took 119.63 ms against Codex at 73.51 ms. The parallel version used more CPU. These are local tool timings on a 4 MiB synthetic tree with no model inference. The reported improvement requires source newer than the alpha.10 download.

## Alpha.10 terminal comparison

On [this warm terminal trial](../evidence/alpha10/files/README.md), the default grouped search had a lower median than Codex with four ripgrep workers on five of six workloads. The exception was the 8,192-file tree. Both clients started once outside the timings. The measured request used four literals and had to agree on hits, locations and an absence. No model ran.

| 8,192 files, 4 MiB total | Median ms | p95 ms | Rounds faster than Codex with four workers |
| --- | ---: | ---: | ---: |
| NymCode grouped | 117.350 | 155.972 | 1 / 100 |
| NymCode with three concurrent readers | 65.523 | 96.196 | 56 / 100 |
| Codex with four ripgrep workers | 66.792 | 88.251 | — |
| Four-worker ripgrep directly | 32.399 | 44.024 | — |

The optional readers cut the median substantially relative to NymCode's default. Against Codex the median paired time ratio was 0.994 and NymCode took longer at p95. This leaves a clear opportunity to improve many-small-file reads. Eight excerpts totaling 2,048 bytes from a 32 MiB file took 40.984 / 54.265 ms in NymCode, 71.966 / 121.043 ms through warm Codex and 37.509 / 46.811 ms in sed directly. That workload started a new NymCode process for every request.

## Earlier fresh-process comparison

**The opt-in reader lowered search p50 from 87.301 to 51.680 ms on 8,192 files.** CPU use rose 44.5% and peak RSS rose 256 KiB at p50. Four-worker ripgrep from the installed Codex distribution took 27.415 ms. NymCode checked the content twice and screened it for disclosure. The ripgrep comparison covers matching paths, line numbers and byte offsets. These local measurements exclude the rest of the Codex harness.

## Try the optional directory reader

```sh
nymcode search --base ./project --context . --parallel "first literal" "second literal"
```

In the terminal, choose one live root with `/context .`, then enter `/find-all --parallel ["first literal", "second literal"]`. You can use one to four terms. `/find` always treats its entire argument as a literal. The option applies to this one grouped request. It does not alter subsequent searches, agent tools or file views.

Use `--parallel` when elapsed time matters more than extra CPU. It requires Linux x86-64 and a single live root. The ordinary reader remains the default. Other platforms, private revisions, single files and selections outside the root return a clear error for this option. Omit the flag to use those paths.

Three workers can run when at least 4,096 selected files share a flat root, four CPUs are available, both the memory allowance and reported headroom reach 34 MiB and no shared pool limit applies. If those conditions fail, the search continues serially. A group contains up to 96 files. The original revision headers, names and contents must fit within 64 KiB together. The first group that does not fit and all later groups use the ordinary reader. Every file still goes through content and identity checks. The option cannot extend the selected directory or permissions.

Only an opted-in successful answer includes the JSON field `result.parallel`. Its `readers` count is zero when no group completed in parallel. `observed_files` and `rechecked_files` count the files handled by the concurrent readers on each walk. `result.files` still covers the entire selection. The benchmark rejects a timed sample if either walk falls back.

### Local searches across folders

With Sandboxed access on Linux x86-64, alpha.12 also accepts `/find-all --parallel @"../Billing Kit" ["fee","tax"]`. The folder must pass the same exclusions as the serial command. This option applies only to the named local lookup. It leaves access, private draft handling and later agent decisions alone.

The result shows the number of files the workers searched and rechecked. Counts describe work done in parallel. An unchanged repeat can compare a complete new read against its last identity, with zero second-pass files. A change to an eligible original, even one with zero matches, requires a new comparison. When a group will not fit, the standard reader finishes the search. A fully serial answer says so. See the [paired terminal trial](../experiments/search/folder-workers/README.md).

### Same executable, different reader

[100 randomized rounds](../evidence/development/search8192/optional.jsonl) on the 8,192-file fixture used the same executable for both NymCode commands. Every round also ran the direct ripgrep control and two isolated prototypes. One recorded warm-up per arm was excluded from the summary. Each timing includes a fresh process. The [driver](../scripts/bench_parallel_search.py) checks the full answer and compares the identity on every trial. It uses the [nearest-rank percentiles](../scripts/compare.py) throughout.

| Arm | p50 / p95 elapsed ms | p50 CPU ms | p50 peak RSS KiB |
| --- | ---: | ---: | ---: |
| Ordinary NymCode | 87.301 / 133.781 | 87.284 | 4,956 |
| NymCode with `--parallel` | 51.680 / 83.038 | 126.129 | 5,212 |
| Direct four-worker rg | 27.415 / 33.360 | 61.036 | 6,400 |
| Two-worker prototype | 60.094 / 91.828 | 104.771 | 4,908 |
| Three-worker prototype | 51.740 / 75.570 | 123.547 | 5,160 |

The option finished before ordinary NymCode in 96 of 100 rounds and before ripgrep in one. Its paired p50 time ratio was 0.6164 against ordinary NymCode. Elapsed time through the first walk fell from 43.716 to 24.992 ms at p50. The independent recheck fell from 38.329 to 22.317 ms. Reducing the prototype from three workers to two saved 15.2% CPU but raised elapsed p50 by 16.1%. Three workers therefore remain the explicit latency option.

All 23 post-run controls passed. They include a single available CPU, tight memory allowances, a nested directory, early and late oversized files, dense and non-ASCII hits, links, a FIFO, changed file contents, modes, object identity and disallowed selections. The same build also passed the [42 general file safety checks](../evidence/development/search8192/optional-safety.json).

**Keep the ordinary reader as the default.** The CPU and peak RSS increases exceed the [revision 3 safeguards](PRD.md). The trials cover one generated workload family on a shared Linux host. The separate streaming experiment below also regressed the p95 for excerpts and remains archived.

## Earlier concurrent reader prototypes

Each row covers 100 randomized rounds on the same machine and CPUs 1–4. Each arm ran once per round as a fresh process after one warm-up. Times are p50 / p95 in milliseconds. Wins and ratios compare the experimental reader to the original NymCode build at `7b28124` in the same round. The ratio column gives the p50 of those individual ratios. All percentiles use [nearest rank](../scripts/compare.py).

| Workload | Original NymCode | Experimental reader | Direct command | Wins · ratio |
| --- | ---: | ---: | ---: | ---: |
| [8,192 files × 512 B](../evidence/development/search8192/ordered-reader.jsonl) | 92.049 / 127.088 | 55.335 / 80.269 | rg 29.312 / 43.230 | 96 · 0.611 |
| [32 MiB search](../evidence/development/search8192/stream-reader.jsonl) | 55.110 / 91.540 | 45.097 / 75.557 | rg 22.325 / 34.213 | 87 · 0.825 |
| [32 MiB excerpts](../evidence/development/search8192/stream-reader.jsonl) | 43.249 / 57.807 | 38.573 / 73.137 | sed 36.948 / 54.251 | 67 · 0.911 |

The next table gives p50 CPU milliseconds / p50 peak RSS in KiB. The directory reader traded 41.431 ms of additional CPU for 36.714 ms less elapsed time at p50. A build or local model competing for those cores may see a different outcome.

| Workload | Original NymCode | Experimental reader | Direct command |
| --- | ---: | ---: | ---: |
| 8,192 files | 91.568 / 4,996 | 132.999 / 5,160 | 65.527 / 6,272 |
| 32 MiB search | 54.779 / 5,060 | 58.372 / 5,204 | 22.205 / 34,944 |
| 32 MiB excerpts | 42.997 / 5,060 | 49.110 / 5,076 | 36.734 / 896 |

Nine-round pilots of the [first directory reader](../evidence/development/search8192/three-reader-pilot.jsonl), [ordered directory reader](../evidence/development/search8192/ordered-reader-pilot.jsonl) and [revised stream reader](../evidence/development/search8192/stream-reader-pilot.jsonl) are separate from these figures. The directory pilots ran alongside compilation. The first design won seven of nine pairs but increased p95 from 146.505 to 194.788 ms. Only the second proceeded to a 100-round directory study.

### How the readers differ

The controller still hashes the canonical directory stream in sorted order. Both directory experiments use three scoped readers on 64-bit Linux. They require at least four available CPUs, at least 2 MiB above the controller admission floor and a flat project root with at least 4,096 selected files. Each reader checks metadata on up to 96 names and fits the original file headers and bytes into 64 KiB. If a group does not fit, NymCode switches back to the ordinary reader for that group and the rest of the walk. This makes the tested case favorable to batching. A single large file early in the sort order can remove almost all of the benefit.

The first design waits for the controller to admit each group. The second passes an ordering token from one reader to the next as soon as the preceding preflight succeeds. Each reader can have two pages in circulation. An incomplete preflight prevents later groups from reading bodies. Only the controller merges counts and hit excerpts, in sorted order. It preserves the first eight matches per literal.

The large-file experiment overlaps two first-pass operations on single files of at least 8 MiB. The descriptor owner reads and hashes the bytes. A scoped consumer screens UTF-8 text and extracts matches or excerpts. Two recyclable 256 KiB pages include an extra 262 bytes each for boundary text. A preliminary design dropped the recycle receiver before the consumer had finished. A missing final excerpt stopped the pilot. The revised design keeps that receiver alive and requires an explicit acknowledgment that the consumer reached the exact file length. The independent second walk remains serial.

The 26 extra [directory controls](../evidence/development/search8192/tree-edge.py) compare complete answers and denials at worker boundaries, with empty files, 64 KiB framing and overflow, changing fallback points, eight simultaneous literals, late disclosure markers and constrained memory. They also compute the directory revision independently. The 21 extra [stream controls](../evidence/development/search8192/stream-edge.py) check Unicode splits, byte and line requests, exact and partial final blocks, both pin schemes and denials at the beginning, across a page and near EOF. Every experiment also passed 42 general file safety checks. These tests do not prove correctness under every possible scheduler or concurrent filesystem change.

## Earlier readers

The [serial prototype](../evidence/development/search8192/serial.patch) reduced the paired p50 time for 8,192 files by 7.1% in the first trial and 9.6% in a follow-up. The first trial's p95 rose 13.9%. Direct four-worker ripgrep finished first in all 200 pairs against this prototype. The long-read results changed direction across trials.

The serial ratios exceed 0.85, the high-percentile results vary and both studies use one generated workload family. An [earlier prototype](../evidence/development/search8192/one-reader.patch) that handed pages from one scoped reader to the controller also failed its short preliminary comparison. Both patches are archived experiments.

### Complete results

Each time is p50 / p95 in milliseconds for a fresh process. A win means the serial prototype finished before the original NymCode build in the same randomized round. The ratio is the p50 of the 100 paired prototype times divided by the corresponding original times.

| Search or read | NymCode at `7b28124` | Serial prototype | Direct command | Wins · ratio |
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

### CPU and peak memory

Each cell gives median child CPU milliseconds / median peak RSS in KiB for the first trial. The [launcher](../scripts/measure_child.cpp) uses Linux `wait4` to measure the child from fork through exit. RSS counts shared resident pages in full. These counters exclude the launcher, file cache outside the process, other processes and any model.

| Input | Original NymCode | Serial prototype | Direct command |
| --- | ---: | ---: | ---: |
| 8,192 files | 93.422 / 4,932 | 87.150 / 4,788 | 65.303 / 6,272 |
| 1,024 files | 21.833 / 4,932 | 20.936 / 4,788 | 13.201 / 3,584 |
| 32 MiB search | 56.668 / 5,060 | 55.109 / 5,044 | 23.143 / 34,944 |
| 32 MiB excerpts | 43.438 / 5,060 | 44.847 / 4,916 | 39.395 / 896 |

The [nine-round pilot](../evidence/development/search8192/one-reader-pilot.jsonl) of the scoped reader ran under competing load. On the 8,192-file tree its median time was 126.15 ms against 113.63 ms for the original, with 122.905 ms against 105.876 ms of median CPU. This was a screening experiment. Its measurements are separate from both 100-pair trials.

### What the earlier experiments changed

- The serial prototype uses descriptor-relative Linux metadata operations on short regular directory leaves. It compares device, inode, mode, link count, length, modification time and change time before and after reading. It retains the independent EOF check, second walk and revision encoding. The root directory walker borrows each name until a hit needs a copy.
- The serial reader also keeps the overlap for UTF-8 and literal matching outside each fresh 64 KiB read. This gives the large-file digest full aligned blocks. It costs up to 262 extra bytes of buffer capacity.
- The scoped reader trial overlaps ordered file I/O with screening, hashing and matching on two reusable 64 KiB pages. One reader charges the actual file lengths in directory order before reading. No index, retained file contents, provider calls or project execution are used.

## What the checks cover

The [four literals](../scripts/bench_find_all.py) match the first, last and middle lines plus an absent term. Each source line is 64 bytes. Both NymCode builds must agree on the entire answer, including the order of hits, excerpts, truncation, omissions, full revision and byte offsets. Ripgrep must return the same matches, paths, line numbers and byte offsets after sorting. The [excerpt task](../scripts/bench_ranges.py) requests eight groups of four lines across a 32 MiB file. The driver compares all 2,048 output bytes. NymCode additionally screens the source and reopens the selection to recheck identity and content.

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
CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=1 cargo build --release --offline --locked --bin nymcode
```

From the current repository root, set `OLD` and `NEW` to the absolute paths of the resulting binaries and `TMPDIR` to a private executable tmpfs directory. Use Python 3.11 or newer, g++, GNU sed and ripgrep. The driver selects the first `rg` and `sed` on `/usr/local/bin:/usr/bin:/bin`. Check the binary digests in the saved header.

```sh
python3 -ISB scripts/bench_8192.py --control "$OLD" --nymcode "$NEW" --cycles 100 --out fresh.jsonl
taskset -c 1-4 python3 -ISB scripts/bench_8192.py --control "$OLD" --nymcode "$NEW" --cycles 100 --out pinned.jsonl
python3 -EsB scripts/check_port_safety.py "$NEW" fresh-safety.json
```

### Repeat the reader comparisons

Apply one of the three [controller-coordinated](../evidence/development/search8192/three-reader.patch), [ordered](../evidence/development/search8192/ordered-reader.patch) or [streaming](../evidence/development/search8192/stream-reader.patch) patches to a fresh copy of the same pinned source. The first two patches target the tree. The last targets large reads. Each patch was replayed against the pinned scanner and compared byte for byte with the source used to build that candidate. Use the release settings above. `TREE` below points at the ordered reader binary and `STREAM` at the revised streaming binary.

```sh
E=evidence/development/search8192
for sample in three-reader-pilot ordered-reader-pilot stream-reader-pilot ordered-reader stream-reader
do
  python3 -ISB scripts/bench_8192.py --audit "$E/$sample.jsonl"
done
taskset -c 1-4 python3 -ISB scripts/bench_8192.py --control "$OLD" --nymcode "$TREE" --cycles 100 --cases tree --out tree.jsonl
taskset -c 1-4 python3 -ISB scripts/bench_8192.py --control "$OLD" --nymcode "$STREAM" --cycles 100 --cases large ranges --out stream.jsonl
python3 -ISB "$E/tree-edge.py" "$OLD" "$TREE" tree-edge.json
python3 -ISB "$E/stream-edge.py" "$OLD" "$STREAM" stream-edge.json
```

### Reproduce the opt-in experiment

The release binary for both ordinary and opted-in commands used the pinned `7b28124` sources with only the two scanner files from `e4e0bf1` and their build registration. The resulting binary SHA-256 was `b70a5f439646c1befb78fba1a95b007edfd19fa331c1c593d1ecbe1d55c7a177`. This isolates the search change while the rest of NymCode evolves. Build the two- and three-worker prototypes from separate copies using the ordered reader patch above. In the two-worker copy, change only `const WORKERS: usize = 3;` to `const WORKERS: usize = 2;`. Both prototypes dispatch automatically on this fixture.

To prepare the opt-in source in a new disposable directory, run these commands from the repository root.

```sh
TREE=$(mktemp -d)
git archive 7b28124 Cargo.toml Cargo.lock build.rs crates src guest tests/fixtures | tar -x -C "$TREE"
git archive e4e0bf1 src/source/scan.rs src/source/scan/readers.rs | tar -x -C "$TREE"
git diff e4e0bf1^ e4e0bf1 -- build.rs | (cd "$TREE" && git apply -)
(cd "$TREE" && CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 \
  CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=1 cargo build --release --offline --locked --bin nymcode)
```

Set `NYMCODE`, `TWO` and `THREE` to the three executable paths and `TMPDIR` to an executable private tmpfs directory. The two prototype arguments are optional for a fresh ordinary-versus-parallel comparison. The audit only inspects the saved evidence.

```sh
taskset -c 1-4 python3 -ISB scripts/bench_parallel_search.py --nymcode "$NYMCODE" \
  --prototypes "$TWO" "$THREE" --cycles 100 --out optional.jsonl
python3 -ISB scripts/bench_parallel_search.py --audit evidence/development/search8192/optional.jsonl
```

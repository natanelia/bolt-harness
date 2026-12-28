# Parallel search on 8,192 files

[The earlier result](../../../docs/SEARCH8192.md) was close on the median and worse in the tail. Does another reader, with the same four CPUs, make the whole terminal search faster? Does it cost more CPU or memory? This development experiment leaves the shipped app alone.

## What changes

Each patch applies independently to `d893691`. The release has one writer and up to three background readers. Each worker preflights a group of up to 96 names, waits for the previous group to admit it, then reads the group and hands a frame to the writer in order. A single scan uses the same directory handle for every worker. Duplicating a file descriptor would still share its open file description.

| Build | Ordinary `/find-all` | Explicit `/find-all --parallel` |
| --- | --- | --- |
| Release | One ordinary reader | Three workers and a separate writer |
| [duo](duo.patch) | One reader with a reusable group buffer | Three readers, each opening `.` relative to the validated directory descriptor, with fallback to the existing handle |
| [quad](quad.patch) | Same grouping as duo | Four readers with separate handles, plus the writer |
| [self](self.patch) | Same grouping as duo | Three background readers and a writer that also reads every fourth group |

Each group must fit a 64 KiB frame and the whole selection must have room for every group's worst case. The buffer stores the original revision input, including file identity, mode, name and contents. The reader validates the same directory entries before and after each read. The writer handles frames in path order and retains the original hit limits. If a group cannot use the fast path, ordinary scanning resumes at its first file. A read failure terminates the operation. The full second pass still runs on success.

## Reproduce

Start with a private folder outside the checkout for `RUN` and absolute paths to the alpha.10 Linux x86-64 musl release, Codex CLI 0.172.0-alpha.2 and the three trial binaries. The [driver](measure.py) checks hashes for the shipped control and both reference tools. Use the [pinned release toolchain](../../../docs/BUILD.md) with the checkpoint feature. For each label, extract the baseline into an empty build tree, apply only its patch, then run its Rust tests and produce a fresh release build there. For example, from this repository:

```sh
lab=experiments/search/dispatch
python3 -ISB -m unittest discover -s "$lab"
for name in duo quad self; do
    mkdir "$RUN/$name" || exit 1
    git archive d893691 | tar -x -C "$RUN/$name" || exit 1
    here="$PWD/$lab/$name.patch"
    (cd "$RUN/$name" &&
        git apply --whitespace=error "$here" &&
        cargo test --offline --locked --features checkpoint --bin bh source::scan &&
        cargo zigbuild --offline --locked --release --target x86_64-unknown-linux-musl --features checkpoint --bin bh &&
        cp target/x86_64-unknown-linux-musl/release/bh "$RUN/bh-$name") || exit 1
done
taskset -c 0-3 python3 -ISB "$lab/measure.py" \
    --release "$RELEASE" --codex "$CODEX" \
    --reader duo 3 "$RUN/bh-duo" --reader quad 4 "$RUN/bh-quad" --reader self 4 "$RUN/bh-self" \
    --rounds 20 --capture "$RUN/development.jsonl"
python3 -ISB "$lab/measure.py" --audit "$RUN/development.jsonl"
```

The test uses generated files, an empty home for Codex and the read-only, network-disabled `command/exec` interface to the same ripgrep as the direct reference. It sends no model request. Every measured arm gets one excluded warm-up. Each round shuffles all arms. Each Bolt search starts with a cleared selection and a new `/context .` outside the clock. Wall time includes writing the command, reading the complete answer and receiving the next prompt. Each terminal has its own executable inode. For Bolt, process CPU includes the worker threads, memory is proportional set size (PSS) just after the answer and peak RSS is approximate. No CPU or memory ratio is inferred for the other tools. They return matching file locations from one pass, while Bolt also returns excerpts and rechecks the live tree. This compares tools under different obligations.

Reject any changed match, revision, omitted file, invalid result on [23 controls](../../../scripts/bench_parallel_search.py) or altered workload. Exclude incomplete captures. In the pilot, screen by the worst ratio of median and p95 wall time relative to the corresponding release command. Check CPU and PSS against the release and flag increases above 5%. Repeat promising cases with a fresh seed and at least 100 rounds before interpreting latency. Absolute results and paired wins matter more than a pilot ranking. A narrow synthetic win cannot make a new default safe.

### Empty input and build identity

A test entered an empty plan directly. In the four-reader experiment, the first worker could exit before the controller sent its initial permit. This returned an incomplete-batch error. The public command requires thousands of entries before making a plan. All three patches now return immediately on zero entries and exercise the same terminal lengths, fallbacks and ordered errors.

Use independent build directories as above. A shared Cargo target with older source timestamps once reused the same test executable across separate trees. Those apparent passes were discarded. The repeat checked the compiler's reported source directory, the content hash of each distinct test binary and all 21 search tests per build with the checkpoint feature enabled.

| Reader | Search tests | SHA-256 of the local test executable |
| --- | ---: | --- |
| duo | 21/21 | `4433af9ac313f2f886a9d3fd499a610d83b1243fdc04109c3a5a51c355d192e8` |
| quad | 21/21 | `38626f517b34dbd6d6784b060f4f13c7317f92060dd50e656d001701d7a31aca` |
| self | 21/21 | `a007321547dd07d8c7f64e07eac9aae17574c8f071b3f9c1d389ccf58c5d40ac` |

These debug artifacts contain machine-specific build paths. Their hashes distinguish the local executions. Do not use them as release checksums.

## Check the ordering protocol

[ReaderLanes](model/ReaderLanes.tla) explores nine consecutive groups, three schedules, out-of-order completions, failed reads, a metadata fallback, cancellation and drain. Each issued group has a permit from its predecessor. An error must stop its own lane. Only the contiguous successful prefix can enter the revision. The shared writer has no independent worker to run its own groups ahead of the commit index.

Run from the root after [installing the two formal tools](../../../formal/README.md):

```sh
python3 -ISB experiments/search/dispatch/model/check_lanes.py --tlc-jar "$TLC"
```

TLC 1.8.0 and tla-ts 0.0.24 [both explored](model/ReaderLanes.report.json) 8,686 distinct states to depth 29. They checked termination, rejected six deliberately incorrect variants and reached five required cases, including two failures completing out of order and a shared writer reaching the final group. This finite abstraction assumes admitted I/O eventually returns. It does not cover OS scheduling, Rust channel wiring, path validation or the contents of frames. Real process tests remain necessary.

## Results on Linux x86-64

**Keep the existing reader.** The apparent win with three private directory handles in the [20-round screen](pilot.jsonl) disappeared in the [100-round repeat](repeat.jsonl). Four readers also cost more CPU. None of the changes qualifies for a new default.

The screen used seed 179313. For each metric, the number below is the largest ratio to the release across both commands at both p50 and p95. Smaller is better.

| Change | Wall | CPU | PSS |
| --- | ---: | ---: | ---: |
| Three separate handles | 0.973 | 0.976 | 1.003 |
| Four separate handles | 0.996 | 1.073 | 1.000 |
| Writer also reads | 1.038 | 1.101 | 1.004 |

The repeat used seed 604349. Times are milliseconds. PSS is the median in KiB. Wins are strict paired wall-time wins against the Codex tool in the same round.

| Tool | p50 | p95 | CPU p50 | PSS | Wins / 100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct ripgrep, four threads | 33.719 | 45.743 | — | — | 99 |
| Codex tool, four threads | 69.793 | 117.183 | — | — | — |
| Released Bolt, ordinary | 123.564 | 166.545 | 123.673 | 3,900 | 5 |
| Separate handles build, ordinary | 122.260 | 171.502 | 121.667 | 3,904 | 5 |
| Released Bolt, parallel | 69.041 | 140.261 | 169.022 | 3,896 | 57 |
| Three separate handles, parallel | 70.737 | 122.584 | 172.852 | 3,904 | 43 |

The released parallel reader finished first in 57 pairs against Codex, with a higher p95. The trial reader reduced that p95 relative to Bolt, but lost at the median. The read protocol still does a second pass. Both experiments used 8,192 generated files (4 MiB total), warm overlayfs, a Xeon Platinum 8573C, kernel 6.18.64, Python 3.12.14, four logical CPUs and a four-CPU quota. Neither run recorded cgroup throttling. Ambient contention can still change the tail. The same host also held mostly idle churn sessions. All builds completed the controls and returned the intended results. This measures one local tool interaction on one workload. It excludes inference and human review.

To recompute the table, run `python3 -ISB experiments/search/dispatch/measure.py --audit experiments/search/dispatch/repeat.jsonl`. Use `pilot.jsonl` for the first screen. The reference versions were Codex CLI 0.172.0-alpha.2 and ripgrep 15.2.0. Full binary identities and the trial order are in the raw files.

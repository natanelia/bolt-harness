# Four questions, one Code Mode request

[This Linux driver](bench_grouped.py) compares two programs on **one executable** with grouped Code Mode support. A scripted client connects to a fresh `bh ask --provider session --code-mode` process over standard input and output. It sends one program and finishes with one cited answer. No model, network service or project interpreter is involved.

- The scalar program calls `tools.search({query})` four times.
- The grouped program calls `tools.search({queries})` with the same four independent literals in the same order.
- Both then call `tools.read` on the first hit of the first query. This dependent read stays separate.

The two shapes contain 1 Python file of 521 bytes or 56 Python files totaling 180,633 bytes. The driver creates them in its own temporary project. It independently checks the sealed manifest, the exact counts of 1, 1, 2 and 0, the hit positions, excerpts, ordering, truncation and selection labels, the exact line reference and five ordered evidence keys. The tool response must report five charged calls. Each receipt must report two decisions, no external effects, no provider requests and no changes. The client makes no inference. Token fields must be unknown with `client unobserved` coverage.

## Matched results

A grouped call shares a single authorization check on a pinned workspace. The controller still searches separately for each literal. It can avoid reopening the entire selection between independent searches. It must confirm source and policy before returning the result. The standalone `bh code` path already checks one workspace for the whole program.

| Selection | Program | Tool p50 / p95 ms | Process p50 / p95 ms | PSS p50 KiB | Exchange bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| [1 file, 521 bytes](narrow.jsonl) | Four separate calls | 1.94 / 5.49 | 13.30 / 35.94 | 4,652 | 1,946 |
| [Narrow replay](narrow.json) | Grouped | 1.72 / 5.42 | 12.68 / 31.61 | 4,644 | 1,874 |
| [56 files, 180,633 bytes](wide.jsonl) | Four separate calls | 5.93 / 11.41 | 22.27 / 46.92 | 4,928 | 1,954 |
| [Wide replay](wide.json) | Grouped | 3.85 / 11.02 | 20.71 / 42.86 | 4,924 | 1,882 |

On 56 files, grouped tool calls took a median 0.673 times as long within pairs, with 78 wins out of 100. The process ratio was 0.897, with 67 wins. On one file the process ratio was 0.952, with 55 wins. The agent made two decisions and spent five units of the eight-call allowance in both arms. This is an explicit option. No automatic rewriting, default batching or timing guarantee follows from the measurements.

The candidate uses [one change](search.patch) on [the recorded commit](record.json) with [a verified source identity](bound.json). The final help and catalog examples came later. These timings belong to this candidate. A fresh capture needs the same executable in both arms. The shared host ran Linux 6.18.64 x86-64 on a Xeon Platinum 8573C, with a four-CPU quota and affinity 2 and 3. The [narrow pilot](pilot-narrow.jsonl) and [wide pilot](pilot-wide.jsonl) stay separate.

[59 command cases](conformance.json) checked full counts, independent 24-hit limits, invalid requests, excluded source, eight-call exhaustion, selected extensions and unchanged workspaces. The first driver expected an explicit false for a disabled capability. Bolt omits that flag. The [updated checker](conformance.py) accepts either encoding and still rejects true. The [model](model/README.md) independently compares budget, visibility and evidence in finite examples.

## Reproduce

For an offline replay, run from the trusted source root.

```sh
LAB=experiments/addons/grouped-search
PIN=60ea941444337ec4d6673e13767af9ef274a511d2eb847145ad096fafe6e9c09
for size in narrow wide
do
  python3 -ISB "$LAB/bench_grouped.py" --historical --audit "$LAB/$size.jsonl" --sha256 "$PIN" | cmp - "$LAB/$size.json"
done
```

For the trial build, apply `search.patch` to a fresh tree at the revision in `record.json`. Use a new target directory with Rust 1.100.1 and Zig 0.14.1. From there, run `cargo-zigbuild rustc --bin bh --offline --locked --release --target x86_64-unknown-linux-musl --features checkpoint -- --emit=llvm-ir`. Return here to run the checks. Use the actual digest of the new executable as `PIN` in a fresh trial.

Run from the trusted source root with Python 3.11+ on a Linux host that exposes PSS for the controller. Set `LAB` to the folder containing this guide. Set `BH` to the absolute path of the reviewed executable and `PIN` to its expected SHA-256. Select two available logical CPUs on the measurement host. Use the same pair for every arm.

```sh
set -eu
python3 -ISB "$LAB/test_bench_grouped.py"
OUT=$(mktemp -d)
for size in narrow wide
do
    taskset -c 2,3 python3 -ISB "$LAB/bench_grouped.py" "$BH" --sha256 "$PIN" \
        --shape "$size" --pairs 2 --out "$OUT/pilot-$size.jsonl" > "$OUT/pilot-$size.json"
done
```

Review both pilots and preserve any failure logs. Run the main series with the same executable, drivers and shell settings.

```sh
for size in narrow wide
do
    taskset -c 2,3 python3 -ISB "$LAB/bench_grouped.py" "$BH" --sha256 "$PIN" \
        --shape "$size" --pairs 100 --out "$OUT/$size.jsonl" > "$OUT/$size.json"
    python3 -ISB "$LAB/bench_grouped.py" --audit "$OUT/$size.jsonl" --sha256 "$PIN" > "$OUT/$size-replay.json"
    cmp "$OUT/$size.json" "$OUT/$size-replay.json"
done
```

The replay reads the records and the trusted scripts without running the executable. The output files must be new. Each series retains a separate warm-up pair followed by the measured pairs. The order is randomized in blocks of two pairs so each arm runs first equally often over 100 pairs. Each invocation has its own private home. The two arms read the same unchanged files. A failed launch or assertion stops capture, keeps all preceding rows and writes a failure record when possible. No automatic retry or partial series is eligible for a timing summary.

## Interpret the intervals

Use the paired distribution of `tools_ns` as the primary measure of work removed. It starts at the first complete decision prompt and includes sending the program, checking the observation framing and receiving the next decision prompt. `process_ns` runs from immediately before process creation through observed exit. It includes the session setup, program exchange, finish request and exit. The driver separately calls `bh explain` to replay the receipt after the measured process exits. No human review is timed.

`wire_bytes` includes the program request, result and next prompt with JSON Lines framing. The replay reconstructs these bytes from the scripted action, task identity and expected results. The grouped request saves 72 bytes in both fixtures. `session_bytes` includes the opening frames, tool exchange, finish request and terminal event. The opening and terminal frame lengths are observed counters. The terminal event includes variable runtime metrics. This excludes the separate receipt replay, local journal and provider protocol.

`pss_kib` is the controller’s peak sampled PSS in the receipt. Sampling may miss short peaks. Other host activity affects memory sharing and elapsed time. Compare nearest-rank p50 and p95, the within-pair grouped/scalar ratios and both orders. Neither shape measures repository-wide live search, model quality, billed cost, arbitrary tool programs or a different operating system.

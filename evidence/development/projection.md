# Cost of assembling model requests

This experiment measures local serialization on synthetic observations. Each sample starts a new sequence with its own fixed request fields. Each resulting request must equal the reference bytes, including escaping and field order. The controller's full outgoing privacy checks, authorization, network, model and receipt costs are outside this timer. These results cannot establish an end-to-end speedup, resident memory usage, provider cache behavior or a billing benefit.

## Method

The [harness](../../scripts/bench_projection.rs) uses the original controller's JSON tree, cleanup loop and serialization from `c233513` as the reference. The other arm links the [production observation window and request encoder](../../crates/nymcode-core/src/projection.rs). Both use an identical synthetic Responses-like envelope, the read-only `bh protocol` schema and a prepared instruction string. Both take ownership of the same observations and pay for creating the request. The memory arm counts live requested bytes under the system allocator. Its totals include each resize as a new allocation and exclude internal allocator work, prebuilt samples, the reference outputs and the process itself. The timing binary uses its normal allocator.

Two runs each used one warm-up per arm, 100 paired samples per case with alternating order, and three separate allocation samples per arm. The host was a shared Linux 6.18.64 x86-64 environment on Xeon Platinum 8573C with a four-CPU quota, Rust 1.100.1, release serde_json and `rustc -O`. Hardware frequency, machine cache state and other tenants were uncontrolled. The timing tails varied strongly. See [run A](projection-a.json) and [run B](projection-b.json) for every sample, fingerprints and summaries.

| Synthetic sequence | Request bytes, either arm | Peak requested bytes, reference → fragments | Median µs, run A | Median µs, run B |
| --- | ---: | ---: | ---: | ---: |
| One short observation | 4,126 | 39,478 → 34,302 | 18.58 → 18.45 | 16.49 → 16.14 |
| Eight short observations | 52,927 | 82,019 → 34,910 | 224.21 → 69.14 | 243.08 → 67.54 |
| Twelve source pages | 589,813 | 352,232 → 217,017 | 3,211.92 → 1,013.23 | 2,797.98 → 631.11 |
| Twelve heavily escaped pages | 740,233 | 379,882 → 202,266 | 6,169.52 → 3,723.59 | 5,061.81 → 2,939.55 |

One short observation had a p95 of 52.98 → 75.49 µs in A and 33.07 → 20.28 µs in B. Treat single-request speed as inconclusive. The smaller retained window and removal of repeated whole-context serialization address the repeated-request case. Every arm sends the same number of bytes.

To reproduce, build a native release with a clean target directory, then run the measurement script against that binary and its locked release dependencies. The build directory may contain only one native serde_json release artifact. With an ordinary Cargo layout, use the following commands.

```sh
cargo build --release --locked
python3 scripts/bench_projection.py target/release/bh --release target/release --pairs 100 --out /tmp/bolt-projection.json
```

## Follow-up on buffer sizing

The paired [200-sample](codec-fit-paired.json) and [400-sample](codec-fit-repeat.json) runs compile the preceding implementation from `91c21d7` and the current code into the same benchmark. The earlier build supplied the same protocol schema to both. Each arm still checks the original unfragmented bytes. The timer alternates which arm goes first. This comparison changes the initial reserve above 16 KiB and subsequent growth from doubling to 1.5×, preserving the 128 KiB wire bound.

| Sequence | Peak requested bytes | 200 pairs, median µs | 400 pairs, median µs |
| --- | ---: | ---: | ---: |
| One short | 34,302 → 34,302 | 26.68 → 26.76 | 16.49 → 16.75 |
| Eight short | 34,910 → 34,910 | 86.10 → 92.57 | 62.83 → 64.24 |
| Twelve pages | 217,017 → 164,108 | 895.36 → 709.92 | 1,027.64 → 739.39 |
| Escaped | 202,266 → 179,440 | 2,960.80 → 2,934.54 | 3,362.35 → 3,253.26 |

The eight-short p95 increased from 443 to 697 µs in the first run and from 476 to 489 µs in the second. Both short workloads had identical allocation counts and capacity. Large-page medians and peak memory favor the smaller growth steps in this limited test. Dense escaping can still require multiple resizes. An exact-size prepass and a smaller growth factor were explored locally and omitted. No provider cost, cross-platform or product-level performance threshold follows from this microbenchmark.

Use only trusted Rust source for the control. The harness compiles it into the test executable.

```sh
git show 91c21d7:src/provider/projection.rs > /tmp/bolt-old-projection.rs
python3 scripts/bench_projection.py target/release/bh --release target/release --pairs 200 \
    --control-source /tmp/bolt-old-projection.rs --out /tmp/bolt-buffer-pairs.json
```

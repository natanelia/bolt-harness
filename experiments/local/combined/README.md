# One model check and a parent that can clean up

The Linux development launcher combines [single verification](../activation/README.md) with [supervision](../supervision/README.md). The prompt appears before Python starts. On activation, the peer hashes the entire pinned model once, then checks that the same open file survived model construction. A process waiting on the child can remove the temporary endpoint after an early interpreter exit. It never repeats a failed model call.

The [combined candidate](candidate.py) uses the two reviewed changes on the same Git inputs as Bolt Local 0.2.0 and changes the native package version to 0.3.0. The [recording](terminal.json) pins both inputs and the resulting executable. This is a lifecycle trial. No weights or requests to an external service were involved.

## Terminal results

All six launch protocol checks and twenty terminal checks passed. These include a missing interpreter, early exits, a stopped child, terminal loss, two normal requests and the [known limits of cleanup](../supervision/README.md). A deliberately stopped child closed in 302 ms. Terminating the supervisor itself can still leave the endpoint behind. Directory replacement never authorizes removing a foreign file.

| 100 warm pairs | 0.2.0 p50 / p95 | Combined p50 / p95 | Median paired change |
| --- | ---: | ---: | ---: |
| Start to prompt, ms | 3.041 / 5.960 | 3.042 / 5.096 | −0.056 |
| First scripted reply, ms | 77.317 / 168.244 | 79.352 / 138.228 | +1.303 |
| Second scripted reply, ms | 12.279 / 29.584 | 12.503 / 31.788 | +0.562 |
| Clean exit and reap, ms | 9.717 / 15.066 | 9.744 / 21.148 | −0.046 |
| Idle process tree PSS, KiB | 4,128 / 4,132 | 4,128 / 4,136 | 0 |
| Active process tree PSS, KiB | 18,319 / 18,347 | 19,137 / 19,161 | +816 |

The extra parent used 712 KiB median PSS and eight descriptors. Its Linux scheduler runtime counter did not increase during the second request. The executable grew by 8,192 bytes. The extra active memory and higher tail on exit are real costs to weigh against cleanup. No local inference speedup follows from these timings.

Linux 6.18.64 x86-64, Xeon Platinum 8573C, Python 3.12.14, one CPU (4) and the same alpha.10 musl controller throughout. This was a shared four-CPU cgroup with 16 GiB, concurrent work on other cores and 1-minute load moving from 3.86 to 4.11. Pressure counters were unavailable. The same seeded shuffle placed each arm first 50 times. Each arm had a new temporary home, project and pseudo-terminal per pair. Functional tests warmed the executable and interpreter caches before measurement.

## Replay

Use the [supervision prerequisites](../supervision/README.md#reproduce) and a clean temporary workspace outside the Git checkout. Set `RELEASE` to an extracted Bolt Local 0.2.0 directory.

```sh
set -eu
lab=experiments/local/combined
taskset -c 4 python3 -ISB "$lab/test_combined.py"
taskset -c 4 python3 -ISB "$lab/candidate.py"
work=$(mktemp -d)
target=x86_64-unknown-linux-musl
export CARGO_TARGET_DIR="$work/target" CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=1
native=$(python3 -ISB "$lab/candidate.py" --prepare "$work/candidate")
cargo test --manifest-path "$native/Cargo.toml" --offline --locked --target "$target"
cargo build --manifest-path "$native/Cargo.toml" --offline --locked --release --target "$target"
cp "$CARGO_TARGET_DIR/$target/release/bh-local" "$work/candidate/"
taskset -c 4 python3 -ISB "$lab/candidate.py" --run "$RELEASE" "$work/candidate" --record "$work/pairs.json"
python3 -ISB "$lab/candidate.py" --verify "$work/pairs.json"
```

The [loader tests](test_combined.py) count bytes through the digest, cover a same-length model change, check cancellation during hashing and construction, and check reuse of the loaded instance. The simulated loader does not exercise the real inference library.

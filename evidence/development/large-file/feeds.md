# Does matching the read size to the identity calculation help?

The [live file scanner](../../../src/source/scan.rs) retains 256 bytes of lookahead on ASCII input so it can screen and match across a page boundary. A full page after the first contains **65,280 fresh bytes**. We measured just the cost of passing those new bytes to the existing BLAKE3 library during the first pass. Every arm must consume the file exactly once and agree with the independent one-shot library call.

| CPU | Input | Existing chunks | Aligned chunks | Buffered fragments |
| ---: | ---: | ---: | ---: | ---: |
| [2](feed-2.csv) | 1 MiB | 0.218 / 0.839 | 0.151 / 0.627 | 0.177 / 0.868 |
| 2 | 8 MiB | 2.626 / 3.943 | 1.806 / 3.519 | 2.123 / 3.367 |
| 2 | 32 MiB | 13.623 / 20.167 | 10.130 / 14.364 | 11.145 / 15.911 |
| [3](feed-3.csv) | 1 MiB | 0.235 / 1.323 | 0.162 / 1.170 | 0.177 / 0.666 |
| 3 | 8 MiB | 3.074 / 7.599 | 2.151 / 4.553 | 2.354 / 5.333 |
| 3 | 32 MiB | 13.337 / 22.497 | 9.857 / 20.505 | 10.956 / 21.402 |

Time in milliseconds, nearest-rank p50 / p95. One warm-up and 102 measured triples per row. Each block of six trials contains all permutations in shuffled order. The aligned arm supplies 65,536 fresh bytes each time. The buffered arm keeps the original input pages, passing through contiguous multiples of 16 KiB and copying the remaining fragments through a temporary 16 KiB buffer.

**At 32 MiB the paired median reduction was 3.684 ms on CPU 2 and 3.389 ms on CPU 3** for aligned input. Allocating and copying the buffer cost part of the difference. The second identification pass already uses whole pages. No file I/O, disclosure screening, source lookup, terminal delivery or provider request is included. A different read size can change syscall counts and the bytes visible at a Unicode boundary. These results alone cannot determine what to ship.

[The full-command follow-up](alignment/README.md) tests this effect in 1,200 paired source reads with the checker and disclosure rules intact.

## Reproduce

The [pilot](../../../experiments/search/live-identity/src/bin/feed-pilot.rs) is a separate Rust program with the locked dependency. We used Rust 1.100.1, a native Linux x86-64 release build, an Intel Xeon Platinum 8573C shared host with four CPUs of quota and 16 GiB of cgroup memory. Two terminal retention experiments were running. Use any two available logical CPUs and run them sequentially.

```sh
cd experiments/search/live-identity
cargo build --release --locked --offline --target-dir target --bin feed-pilot
for cpu in 2 3
do
  taskset -c "$cpu" target/release/feed-pilot 102 > "feed-$cpu.csv"
done
python3 -ISB feed_summary.py feed-2.csv feed-3.csv
```

The [reader](../../../experiments/search/live-identity/feed_summary.py) checks all orders, sizes, fixture identities and sample counts. To audit the saved results directly, run the following from the project root.

```sh
python3 -ISB experiments/search/live-identity/feed_summary.py evidence/development/large-file/feed-2.csv evidence/development/large-file/feed-3.csv
```

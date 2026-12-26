# Can Code Mode skip a read?

**Keep the current interface.** Identifying one unique literal and returning its line saved a tool dispatch. It left the model with the same two decisions. A direct `inspect` with `include_line` already handles this fixture and finished faster on the wider selection.

An [experimental change](citation.patch) lets `tools.search` include a citation when there is one unambiguous hit on a short line. A Code Mode program can still fall back to an explicit read. Compare the three programs on the same [Linux build](record.json) made from alpha.8 with only this change. [The source identity](bound.json) was checked against the executable.

## Local results

Each selection used 120 rounds, one launch of each arm per round, with balanced order and a separate warm-up. These are process timings through exit. Tool intervals are inside the process time. Bytes count request, observation and next decision prompt. They exclude other traffic, including startup. All three arms run in an attached session with Code Mode enabled, one checked reference, zero provider requests and no project execution.

| Selection | Operation | Process p50 / p95 ms | Tool p50 / p95 ms | PSS p50 KiB | Exchange bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| [1 file, 1,034 bytes](narrow.jsonl) | Search then read | 10.44 / 19.27 | 0.98 / 3.14 | 4,448 | 894 |
| Same | Optional citation | 10.82 / 25.95 | 0.87 / 4.08 | 4,448 | 951 |
| Same | Direct inspect | 10.49 / 21.45 | 0.80 / 3.01 | 4,380 | 921 |
| [56 files, 331,238 bytes](wide.jsonl) | Search then read | 20.65 / 40.78 | 4.15 / 9.08 | 4,868 | 896 |
| Same | Optional citation | 19.98 / 50.47 | 3.08 / 8.23 | 4,868 | 953 |
| Same | Direct inspect | 17.98 / 38.43 | 1.56 / 4.56 | 4,800 | 925 |

On 56 files the median **within-pair** reduction in process time was 1.07 ms relative to search then read, with a faster result in 72 of 120 pairs. The optional citation lost 1.87 ms at the median against direct inspection. On one file it lost 0.44 ms against the two-step program. The inline fallback added 57 bytes to both selections. The change misses the [predeclared goals](../../AFTER_ALPHA8.md) on the whole process, p95 and exchange size. There is no live model or billing measurement. Single-host synthetic timings cannot determine performance on another repository.

## Behavior and limitations

[15 standalone cases](equivalent.py) include UTF-8, CRLF, overlapping hits, truncation, no hits, invalid requests, line length limits and an unselected file. A pilot fixture searching for `x` had a second hit in the following word `next`. The control correctly returned two matches. The one-hit fixture now ends in `tail`. [The corrected run](equivalence.txt) compares both paths and revisions.

[12 attached cases](attached.json) include a changed pack, a changed source, overlapping hits, repeated hits and the eight-call ceiling. The first checker incorrectly expected zero session tokens. The [driver](attached.py) requires unknown token counts and `client unobserved`. A named extension moved the fallback code outside the request. Both named calls used 110 bytes, one or two internal calls and both evidence records for the short unique match. A general latency benefit from that variant remains unmeasured.

## Reproduce

Use Python 3.11+ on Linux from the trusted source root. The recorded machine was a shared Xeon Platinum 8573C, Linux 6.18.64 x86-64, Python 3.12.14, four-CPU quota with the measurement process allowed on CPUs 2 and 3. Each log includes host pressure samples. [One exploratory round](demo.jsonl) is separate.

```sh
D=experiments/addons/optional-line
for shape in narrow wide
do
  python3 -ISB "$D/bench_optional_line.py" --audit "$D/$shape.jsonl"
done
```

For a fresh run, apply `citation.patch` to a disposable checkout of the commit in `record.json`. Use a fresh Cargo target, Rust 1.100.1 and Zig 0.14.1 with `cargo-zigbuild rustc --bin bh --offline --locked --release --target x86_64-unknown-linux-musl --features checkpoint -- --emit=llvm-ir`. Set `BH` to that executable's absolute path and return to this checkout.

```sh
python3 -ISB "$D/equivalent.py" "$BH"
python3 -ISB "$D/attached.py" --trial "$D/source.json" "$BH"
taskset -c 2,3 python3 -ISB "$D/bench_optional_line.py" "$BH" --pairs 120 --shape wide --out wide-new.jsonl
```

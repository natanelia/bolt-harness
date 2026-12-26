# Rechecking one large live file

On Linux x86-64 the median time to return eight excerpts from a 32 MiB file fell from **102.4 to 55.8 ms**. The process used **392 KiB more** median peak RSS for that command. This is a development comparison. An independent tool test below includes Codex. Neither experiment runs inference.

A [separate microbenchmark](feeds.md) isolates how much the overlap between search windows costs during the first pass on one large file.

## What changed

The [control](1b9e012.jsonl) and [trial](b4b56f4.jsonl) are successive Rust release builds with the same memory layout rules and checkpoint feature. The trial changes the identity of a single live file at 1 MiB or larger. A file that large cannot enter a private edit scope. Directory searches, name queries, small files, contract identities, saved evidence and private revisions keep their original formats. See [client behavior](../../../docs/FILE_TOOLS.md#keep-a-revision-across-reads).

The checker for each fresh read still observes every byte twice. On each pass the new format binds the original SHA-256 prefix through the file length, the BLAKE3 digest of the body, and the omission count under the `bolt.live-file/2` domain. The body is streamed in bounded pages. The first pass screens the full input and keeps only the requested excerpts. An old revision supplied by a client can require the original calculation alongside the new one on the second pass. An old pin only qualifies if both current observations agree and the historical identity matches exactly. The [bounded model](../../../formal/LargeFile.tla) and [two-engine results](formal.json) cover late changes, withheld data, legacy selection and authority. [Rust tests](../../../tests/source/scan.rs) check the actual byte encodings, boundary, rejections and compatibility.

## Eight excerpts from one file

The table shows median / p95 milliseconds. Each launch uses a fresh process. A parent measures launch to exit with `wait4` and records CPU and peak resident memory. Warm filesystem caches, one warm-up and 100 randomized pairs per row. Each arm returns the same 2,048 bytes and eight exact positions. Before each large-file comparison the harness independently computes the original identity, tests both old and new pins, and freezes both values. The timed comparisons use fresh reads without old pins. The latency of the optional compatibility calculation is outside these results.

| File | Earlier elapsed | Trial elapsed | Earlier CPU | Trial CPU | Trial faster |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 KiB](ranges-128.jsonl) | 3.891 / 5.484 | 3.692 / 5.670 | 3.361 / 5.130 | 3.127 / 5.097 | 53/100 |
| [1,023 KiB](ranges-1023.jsonl) | 6.901 / 10.259 | 6.791 / 10.374 | 6.305 / 8.666 | 6.081 / 8.681 | 54/100 |
| [1 MiB](ranges-1024.jsonl) | 6.301 / 8.663 | 4.895 / 7.689 | 5.703 / 8.087 | 4.273 / 6.483 | 73/100 |
| [4 MiB](ranges-4096.jsonl) | 15.989 / 24.025 | 9.510 / 14.545 | 15.424 / 23.493 | 8.985 / 12.462 | 98/100 |
| [8 MiB](ranges-8192.jsonl) | 27.014 / 32.089 | 14.908 / 18.889 | 26.399 / 31.853 | 14.267 / 18.745 | 99/100 |
| [32 MiB](ranges-32768.jsonl) | 102.373 / 121.429 | 55.809 / 70.396 | 101.193 / 121.283 | 55.429 / 69.809 | 100/100 |

At 32 MiB the median observation took 56.989 → 34.806 ms. The recheck took 41.695 → 17.756 ms. These are separately calculated medians. The 128 KiB and 1,023 KiB conditions exercise the unchanged algorithm. Both had a slightly slower p95 and a small median difference. There is no evidence here to switch smaller inputs.

## Comparison with Codex

Codex CLI 0.172.0-alpha.2 ran a read-only local command in a warm app server with a fresh empty profile and command networking disabled. Direct tools used the same generated files. Only command execution is timed. No credentials, sign-in, inference or actual project files were used. The table gives median / p95 milliseconds across 100 rounds after one warm-up. Each round randomizes the arm order.

| Four literal queries | Bolt `/find-all` | Bolt four `/find` | Codex rg, 1 thread | Codex rg, 4 threads | Direct rg, 1 thread | Direct rg, 4 threads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB](find-128.jsonl) | 1.121 / 3.720 | 4.033 / 7.227 | 48.097 / 73.741 | 47.976 / 73.409 | 3.704 / 6.463 | 3.852 / 7.016 |
| [8 MiB](find-8192.jsonl) | 14.590 / 19.897 | 37.503 / 49.844 | 56.583 / 80.923 | 55.020 / 82.355 | 9.576 / 12.700 | 9.638 / 14.473 |
| [32 MiB](find-32768.jsonl) | 55.922 / 68.676 | 145.468 / 179.762 | 77.466 / 110.297 | 77.669 / 103.856 | 28.802 / 43.133 | 29.772 / 48.963 |

Bolt used one warm terminal and reset selection between arms. The clock covers command submission through the next prompt. Every query's counts, locations and excerpts must match the fixture. The direct and Codex commands use ripgrep 15.2.0 and validate equivalent match locations. The command interfaces and work performed differ. Bolt screens content and checks identity twice. The grouped query beat both Codex arms in 98/100 pairs at 32 MiB. Direct ripgrep had the lowest medians for 8 and 32 MiB. For trees with many small files, see the [separate comparison](../grouped-search.md).

For [eight excerpts from 32 MiB](excerpts-codex.jsonl), one fresh Bolt process measured 59.229 / 111.666 ms. One GNU sed 4.9 command took 53.644 / 109.931 ms directly and 111.852 / 189.098 ms through Codex. Bolt finished first against Codex in 97 pairs and against direct sed in 30. This driver times command and reply using the caller's clock, so times differ from the `wait4` experiment. This workload establishes no whole-agent speed or quality advantage.

## Memory and other costs

The executable grew from 7,041,840 to 7,121,744 bytes. Median peak RSS in the six standalone excerpt tests was 4,160 KiB before and 4,548–4,552 KiB after. We also tested separate installs by rotating eight identical copies per build to vary page placement.

| [Terminal, 100 pairs](layout.jsonl) | Earlier PSS KiB | Trial PSS KiB | Anonymous KiB before / after |
| --- | ---: | ---: | ---: |
| Prompt | 2,772 | 2,788 | 128 / 132 |
| Small file preview | 3,052 | 3,128 | 152 / 152 |
| Waiting for the first model decision | 4,244 | 4,320 | 640 / 640 |
| Citing a line | 4,564 | 4,640 | 640 / 640 |

The preview's file-backed PSS rose from 2,900 to 2,976 KiB. Time to first prompt increased from 1.860 / 4.223 to 2.214 / 5.490 ms. Two more sets of 100 command pairs on [CPU 2](commands-2.jsonl) and [CPU 3](commands-3.jsonl) had the same median peak RSS increases on both cores for version (+16 KiB), read (+204 KiB) and search (+204 KiB). The local question cost 200–204 KiB more. Latency varied across cores. Peak RSS and proportional memory have different meanings. The absolute differences depend on page placement, code paths and file sharing. Neither measure equals heap growth.

### Twelve layout trials

We retained the object files privately and repeated the original link. The resulting binary was byte-identical to the measured trial. We then changed only the linker rules. [All twelve scripts and paired terminal samples](screen.jsonl.gz) include twelve pairs after a warm-up per variant and four executable copies per arm. The four numbers below give the changes in median PSS in KiB in the order prompt, preview, first decision, and citation.

Grouping only BLAKE3 functions increased PSS by 66, 66, 126 and 124 KiB. Also grouping diagnostic and error paths (`dbg`) changed it by −62, −62, −64 and −64 KiB. All other variants had at least one increase. The best small saving came from a screen across many layouts and did not recover the full cost above. We kept the original linker rules. The screen is unsuitable for a latency claim.

## Reproduction

26 December 2026. Shared Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C, four CPUs of quota, 16 GiB limit. The host also handled periodic terminal retention tests. Each header records binary identities, driver conditions and host counters. End counters are in each trailer. No machine was reserved. These are synthetic development fixtures on one host.

From the repository root, build `1b9e012` and `b4b56f4` for x86-64 Linux musl per [build instructions](../../../docs/BUILD.md). The measured range driver is recorded at `a75178d`. The current audit accepts both formats.

```sh
python3 -EsB scripts/bench_ranges.py "$TRIAL" --control "$EARLIER" --live-upgrade --kib 32768 --cycles 100 --out paired.jsonl
python3 -EsB scripts/bench_find_all.py "$TRIAL" --codex "$CODEX" --files 1 --kib 32768 --cycles 100 --out search.jsonl
python3 -EsB scripts/bench_ranges.py "$TRIAL" --codex "$CODEX" --no-serial --kib 32768 --cycles 100 --out reads.jsonl
d=evidence/development/large-file
for f in "$d"/ranges-*.jsonl "$d"/excerpts-codex.jsonl; do python3 -EsB scripts/bench_ranges.py --audit "$f"; done
for f in "$d"/find-*.jsonl; do python3 -EsB scripts/bench_find_all.py --audit "$f"; done
python3 -EsB scripts/bench_layout.py --audit "$d/layout.jsonl"
python3 -EsB scripts/audit_commands.py "$d"/commands-*.jsonl
```

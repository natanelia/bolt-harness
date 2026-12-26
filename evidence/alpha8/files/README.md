# Search and large-file excerpts

Linux x86-64 · INTEL(R) XEON(R) PLATINUM 8573C · 4-CPU quota · 0fe0e4b · bh 5.0.0-alpha.8 · codex-cli 0.172.0-alpha.2

Each trial uses generated ASCII TypeScript, a warm file cache and a signed-out local profile. No model or external service contributes to the timings.

**A single large file and many small files give different answers.** Four queries across one 32 MiB file took a median 57.51 ms in Bolt, 95.39 ms via Codex and 35.17 ms in direct ripgrep with four workers. Over 8,192 files totaling 4 MiB the same comparison took 154.25, 99.79 and 44.64 ms. Holding the total input at 4 MiB and keeping it in one file brought Bolt down to 8.97 ms. This makes the cost per file the next thing to investigate.

Eight excerpts from 32 MiB took 59.32 ms in a fresh Bolt process. A single sed command took 109.90 ms through the warm Codex server and 53.58 ms directly. The separate memory comparison below found a 236 KiB rise in median peak RSS from alpha.7 to alpha.8. This measures a different workload from [an idle prompt](../terminal/README.md).

## Four literal queries

Both Codex and the direct controls run ripgrep 15.2.0 (rev e89fff89ac). The j1 and j4 arms request one and four workers respectively. A single input file can limit actual parallelism.

Bolt issues one `/find-all` or four separate `/find` commands. Each interval runs from submission to the next complete prompt. Both arms exclude initial terminal setup, clearing and file selection, and both include a source identity recheck. The separate arm sums its four intervals. Each direct control launches ripgrep once. Codex pays the request and response cost of the same command through a warm server with read-only permissions and tool networking off.

All paths must locate the same identifiers at the first, middle and final positions and agree on one missing query. The driver also checks revision prefixes, counts and exact excerpts for Bolt and byte offsets for ripgrep. Wire formats and the guarantees of the tools differ.

One excluded warm-up, 100 randomized rounds per workload. Time is p50 / p95 in ms. PSS is the warm Bolt process in MiB just after a grouped search. Peak memory and control-process PSS were unavailable for search.

| Selection | Grouped | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 | Grouped PSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 1.002 / 3.141 | 4.231 / 8.203 | 55.226 / 129.722 | 55.413 / 109.010 | 3.721 / 7.937 | 4.074 / 6.714 | 3.062 / 3.062 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 14.872 / 26.562 | 38.066 / 66.515 | 69.375 / 167.789 | 68.981 / 145.998 | 11.151 / 22.956 | 11.082 / 21.325 | 3.375 / 3.375 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 57.506 / 92.074 | 148.297 / 196.939 | 92.124 / 200.730 | 95.389 / 166.722 | 34.601 / 63.782 | 35.170 / 64.430 | 3.375 / 3.375 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 8.971 / 26.696 | 23.896 / 49.907 | 65.835 / 116.475 | 67.174 / 144.126 | 7.646 / 14.146 | 7.207 / 15.746 | 3.379 / 3.379 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 31.084 / 50.894 | 77.983 / 110.341 | 73.956 / 100.393 | 72.099 / 137.879 | 16.185 / 30.947 | 14.677 / 21.044 | 3.082 / 3.141 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 154.245 / 237.021 | 381.798 / 522.151 | 131.297 / 211.674 | 99.788 / 157.122 | 78.918 / 115.497 | 44.639 / 58.224 | 3.086 / 3.086 |

Faster grouped Bolt rounds out of 100 · median paired time ratio (grouped Bolt / comparator). Values below 1 favor grouped Bolt.

| Selection | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 96 · 0.254× | 100 · 0.016× | 100 · 0.018× | 92 · 0.272× | 94 · 0.281× |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 100 · 0.383× | 100 · 0.209× | 100 · 0.206× | 21 · 1.368× | 13 · 1.323× |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 99 · 0.388× | 96 · 0.609× | 99 · 0.621× | 10 · 1.707× | 10 · 1.656× |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 98 · 0.373× | 100 · 0.132× | 100 · 0.140× | 28 · 1.248× | 22 · 1.280× |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 98 · 0.397× | 99 · 0.435× | 98 · 0.435× | 6 · 1.916× | 1 · 2.196× |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 100 · 0.412× | 27 · 1.147× | 5 · 1.525× | 1 · 1.966× | 0 · 3.614× |

The following one-off setup times are excluded from the search percentiles. Each cell represents one launch.

| Selection | Bolt prompt in ms | Codex initialized in ms |
| --- | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 1.865 | 343.597 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 5.586 | 583.672 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 3.770 | 266.176 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 16.719 | 462.351 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 1.828 | 311.020 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 2.813 | 274.991 |

## Eight excerpts from one 32 MiB file

The [read task](excerpts.jsonl) required eight disjoint four-line excerpts. The collector checked all 2,048 returned bytes. This measures targeted retrieval from a large file. Bolt used one fresh CLI process. Codex used a warm server to run the same single sed command as the direct control. Both used /usr/bin/sed (GNU sed) 4.9.

Bolt’s interval includes source screening, live observation, rechecking, Python JSON decoding and range validation. The sed arms return the requested lines. The comparison omits model decisions, discovery of the requested lines and transfer of the entire file. It collected no excerpt memory counters.

| Path | p50 / p95 in ms | Faster Bolt rounds · median paired ratio |
| --- | ---: | ---: |
| bolt | 59.324 / 81.003 | — |
| codex | 109.896 / 177.111 | 99 · 0.538× |
| sed | 53.579 / 85.493 | 28 · 1.070× |

Bolt observation took 36.176 / 52.776 ms. Its recheck took 18.541 / 24.750 ms. Both intervals are already counted. Codex initialization took 323.851 ms once outside these read timings.

## Peak memory for eight excerpts

The [separate memory run](read-peak.jsonl) used the same 32 MiB input and required the same 2,048 output bytes. Each arm launched a new Bolt process. Linux `wait4` recorded the child’s CPU time and maximum resident set size. The table shows median / p95 over 100 randomized pairs after warm-up. CPU combines user and system time. These timings have a different clock boundary from the three-tool comparison. We did not measure peak memory for Codex or sed here.

| Build | Wall time, ms | CPU time, ms | Peak RSS, KiB |
| --- | ---: | ---: | ---: |
| 5.0.0-alpha.8 | 55.916 / 78.228 | 55.724 / 77.595 | 3,264 / 3,268 |
| 5.0.0-alpha.7 | 55.345 / 74.752 | 54.254 / 74.085 | 3,028 / 3,032 |

All file runs used CPUs 0–3 under a four-CPU quota. The Bolt executable for the file trials was a separate file from the one used by the long-running terminals. Replicate the memory comparison from the source root on Linux x86-64 with Python 3.11+ and g++ with C++23 support, using the original two Linux executables and a fresh output file.

```sh
taskset -c 0-3 python3 -EsB scripts/bench_ranges.py /path/to/alpha8/bh \
  --control /path/to/alpha7/bh --kib 32768 --cycles 100 --no-serial --out peak-new.jsonl
python3 -EsB scripts/bench_ranges.py --audit peak-new.jsonl
```

## Reproduce the comparison

Use Python 3.11+ on Linux x86-64 from the extracted package. Replay the retained results offline without launching any of the clients.

```sh
set -eu
for file in evidence/alpha8/files/find-*.jsonl
do
  python3 -EsB scripts/bench_find_all.py --audit "$file"
done
python3 -EsB scripts/bench_ranges.py --audit evidence/alpha8/files/excerpts.jsonl
python3 -EsB scripts/bench_ranges.py --audit evidence/alpha8/files/read-peak.jsonl
```

For a short local run, use [`./compare.sh`](../../../docs/FILE_TOOLS.md#run-the-short-diagnostic-without-a-client). The full comparison below takes several minutes. It needs the Codex CLI, its command sandbox, ripgrep, GNU sed and four available CPU IDs. It starts a Codex app server with an empty profile and runs local commands on generated files. There is no inference. Choose CPUs that are available on your machine. Start with a fresh output directory.

```sh
set -eu
codex=$(command -v codex)
dest=$(mktemp -d)
echo "$dest"
for shape in 128-1 8192-1 32768-1 4096-1 4096-1024 4096-8192
do
  taskset -c 0-3 python3 -EsB scripts/bench_find_all.py ./bh --codex "$codex" \
    --kib "${shape%-*}" --files "${shape#*-}" --cycles 100 --out "$dest/find-$shape.jsonl"
done
taskset -c 0-3 python3 -EsB scripts/bench_ranges.py ./bh --codex "$codex" \
  --kib 32768 --no-serial --cycles 100 --out "$dest/excerpts.jsonl"
```

[Read trials](excerpts.jsonl) · [Five-client comparison](../cli/README.md) · [Full release audit](../RESULTS.md)

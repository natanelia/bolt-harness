# Rust and CleverLang, first measured overlap

This first CleverLang build contains local commands. It has less linked functionality than the Rust CLI. Treat its memory and file size as observations about this revision. Use a later matched build to make a replacement decision.

Each command starts a new process in a clean environment with private, memory-backed synthetic sources. One warm-up and 100 warm pairs per command ran on an Intel Xeon Platinum 8573C, 4 CPU quota, shared Linux x86-64. Pair order alternates independently per workload. The first arm and workload order use a fixed seed. Results include process startup, two observations of source, rendering and exit. RSS is the kernel's per-child peak estimate in KiB from `wait4`. It differs from proportional and whole-workload memory. No inference or live authorization.

| Work | Rust p50 / p95 ms | CleverLang p50 / p95 ms | Rust / CleverLang median CPU ms | Rust / CleverLang median peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Version | 4.287 / 9.565 | 7.427 / 13.023 | 3.203 / 6.529 | 3446 / 2644 |
| Glob, 64 of 1,024 files | 10.329 / 18.749 | 15.475 / 23.838 | 8.106 / 15.136 | 5028 / 3960 |
| Eight literals in 1,024 files | 35.895 / 48.073 | 57.589 / 86.963 | 34.384 / 56.086 | 5020 / 3948 |
| Eight ranges in 1 MiB | 14.069 / 21.719 | 27.908 / 38.020 | 11.825 / 27.059 | 5044 / 3948 |
| Eight ranges in 8 MiB | 53.701 / 71.457 | 127.372 / 183.017 | 51.556 / 126.677 | 5044 / 3948 |

`initial.jsonl` identifies the exact binaries, source revisions and measurement environment. Rust `7742182` used Cargo release. CleverLang `7bcf437` used Clever 0.4.2 and Clang 19 -O3. Each read, listing and search had to agree with generated expected results. Both arms returned identical results including revision IDs after removing two time fields. Each version matched its own binary. No samples were excluded. Recompute from the Rust repository root with `python3 -EsB scripts/bench_ports.py --audit evidence/development/ports/initial.jsonl`.

Run `python3 -EsB scripts/check_port_safety.py PATH_TO_BINARY FRESH_JSON` to exercise independent controls on new files. Rust passed 42/42. The first CleverLang build passed 41/42 and rejected a valid read combining `--no-history` and `--state`. These controls are separate from timings. The reports keep verdicts and categories. No source or provider content is included.

The independent Rust rebuild in `rust-release.jsonl` produced the same SHA-256 as the earlier native release. Across two trials, clean builds took 325.5 and 403.2 seconds, unchanged builds took 0.38 and 0.43 seconds, and one controller edit took 286.5 and 265.5 seconds. Build samples include variable shared load. Reported times describe the specific configurations only.

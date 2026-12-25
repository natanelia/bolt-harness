# How long does one Rust edit take?

## Stable compiler

A one-line production change invalidates the executable even if every third-party crate is already built. Repeating a command on unchanged input measures a different operation. These [28 wall times](stable.jsonl) include the Cargo command, compiler, linker and one passing Rust test. The [driver](../../../scripts/bench_build.py) runs on an isolated copy and checks the actual new text and the source fingerprint after every edit.

| Test build | Empty target | Unchanged | Median of 5 edits | Edit range | Initial target size |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock Cargo, full debug information | 142.58 s | 0.40 s | 9.83 s | 8.70–13.43 s | 674 MiB |
| Line information | 126.29 s | 1.00 s | 9.91 s | 7.98–10.92 s | 502 MiB |
| No debug information | 117.82 s | 0.94 s | 8.73 s | 8.36–15.73 s | 350 MiB |
| No debug information, incremental off | 109.26 s | 0.42 s | 38.65 s | 35.37–45.46 s | 207 MiB |

**Keep incremental compilation enabled for development.** The last row reproduced a session override for a nearly full disk. Cargo enables incremental compilation of local crates by default in its development and test profiles. The session override was never a Bolt repository default. Turning it off saved 144 MiB after the initial build but added 142 seconds across five edits compared with the same settings with caching on.

The three incremental arms took 53.30, 48.23 and 53.10 seconds respectively across all five edits. Their ranges overlap. The arm with the lowest median took longer in total than the arm with line information. The data supports a space tradeoff and an incremental cache benefit. A small difference between these debug settings cannot establish a universal winner.

### Method and limits

- Linux x86-64, Intel Xeon Platinum 8573C, four CPU equivalents and a 16 GiB shared cgroup. Rust 1.100.1, LLVM 23.1.5, GCC 14.2.0. The hardware and other load are not controlled. Source and target directories were in private memory-backed storage. File sizes count logical bytes, including the incremental cache and Cargo timing reports, with hard links counted once. They are separate from compiler RAM.
- Bolt revision `09a452d773a504fc59d4c483b4233096e477eca4`. Each arm had a new target directory and used four build jobs. The registry was populated, offline and shared. No package installation, network transfer, Git extraction or post-build size walk was charged. An empty target can still benefit from warm operating-system caches.
- Each arm builds once with an initial status text and a unit probe in `src/problem.rs`, reruns unchanged and then changes the same literal five times. Edit order alternates by round. Initial order is fixed. The first build produced 104 nonlocal Cargo artifacts. Every edit recompiled one local test target, with unchanged dependencies. All arms use optimization level zero and debug assertions. There are no release, cross-compilation or application runtime claims.
- This is one synthetic edit shape on one shared Linux machine. Larger structural edits and changes to dependencies, build flags, proc macros, features and toolchains can invalidate much more. No distribution tail, macOS or Windows inference is justified.

### Replay

From a trusted checkout with the toolchain and dependencies installed, run the offline audit or collect a new series. Fresh trials require enough free storage for all four targets. Each temporary tree is discarded after collection.

```sh
python3 -EsB scripts/bench_build.py --audit evidence/development/build/stable.jsonl
python3 -EsB scripts/bench_build.py --revision 09a452d --jobs 4 --edits 5 --out new.jsonl
```

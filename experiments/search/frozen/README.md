# Search a fixed synthetic tree

The [timing results](../../../evidence/development/frozen/README.md) compare the same Rust matcher in three settings. This implementation lives in an isolated test binary. Use only with the generated fixtures supplied by the driver.

| Arm | First answer | Follow-ups | Directory walks |
| --- | --- | --- | ---: |
| `live` | A screened search and an independent confirmation. | A complete fresh observation per query against the previous revision. Any change requires confirmation. | 5 on these unchanged trees |
| `frozen` | The same two walks, a private copy made during the first walk, and full readback. | Search every record in the historical copy. Reject a revoked selection, different revision, bad seal or partial read. | 2 |
| `grouped` | All four queries in one screened pass with one confirmation. | No follow-up. | 2 |

## How the experiment is bounded

[The overlay](experiment.patch) adds three test-only hooks to the source scanner. [The research module](frozen.rs) binds one explicit retention choice to one local fixture and one clock. It never enters ordinary builds. This is a flat TypeScript fixture with at most 8,192 one-page files and no omissions. The ordinary scanner still checks directory membership, name and descriptor identities, disclosure and full revision equality.

The temporary store has a 5 MiB cap. Each record contains a 16-bit name length, 32-bit text length, path and screened bytes. The complete stream must match its original size and digest, including nonmatching rows and data after the last visible hit. One buffer handles I/O, and an entry fits in one 64 KiB source page. The store is private to this process. Any failed historical read discards it. No credentials, persistent history, network call, project execution, thinning of checks, publication or edit permission is involved.

The [driver](frozen_bench.py) runs fresh child processes and records the order, host, script inputs, executable digest, root and leaf metadata, resource counters and timings. It rebuilds all four expected results and the entire v1 revision independently. The output digest covers only query results. `arm=frozen` marks a historical result, checked separately in Rust. No index is trusted on a later launch.

The [formal experiment](model/README.md) models one follow-up and the distinction between history and a new claim of currency. These Rust timings exercise three follow-ups and no return from a historical copy to a current claim. The trial has one principal and a simulated retention choice. It cannot establish cross-process revocation, guest boundaries, recovery from a crash or durability of the copy. It has no path to a normal answer, edit handle, cursor or pin.

## Reproduce

Use a trusted Git checkout with the recorded base revision available, Python 3.11+, Linux x86-64, Rust 1.100.1, Zig 0.14.1, cargo-zigbuild 0.25.1 and the locked dependencies available offline. See [build notes](../../../docs/BUILD.md). Use a private, executable scratch directory with a compatible temporary filesystem.

```sh
set -eu
lab="$(pwd -P)/experiments/search/frozen"
work=$(mktemp -d)
git archive dc22f74763b81b0489fb693bbc86ed626795dba0 Cargo.toml Cargo.lock build.rs src crates guest tests examples integrations | tar xf - -C "$work"
(
  cd "$work"
  git apply "$lab/experiment.patch"
  cp "$lab/frozen.rs" src/source/scan/frozen.rs
  cargo-zigbuild test --offline --locked --release -j 3 --features checkpoint --bin bh --no-run --target x86_64-unknown-linux-musl
)
```

Set `EXE` to the absolute test executable printed above. The release CLI lacks this test module. The regular tests exercise a modified nonmatch, a new caller, wrong revision, truncation, deletion, malformed record, oversized body, cancellation, revoked scope and late corruption. The timing driver runs only the explicitly ignored experiment.

```sh
"$EXE" --test-threads=1 source::scan::frozen::
for files in 64 1024 8192
do
  taskset -c 2 python3 -ISB "$lab/frozen_bench.py" --binary "$EXE" --files "$files" --cycles 100 --out "$work/trees-$files.jsonl"
done
```

To audit the saved records from the source root without starting any Rust process, run

```sh
for files in 64 1024 8192
do
  python3 -ISB experiments/search/frozen/frozen_bench.py --files "$files" --cycles 100 --audit "evidence/development/frozen/block-$files.jsonl"
done
```

The measured executable had SHA-256 `edd3ee157386a29a05ef76e3b9ff579a7c3736a9ce6c56f3590b3e4a0d32a87c`. A new build can differ with compiler inputs and paths. The audit checks consistency and does not authenticate a publisher.

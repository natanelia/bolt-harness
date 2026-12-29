# Large project journals

A project chat can now record thousands of approved paths in one task. NymCode writes the file names, content digests, identities, modes and permissions in bounded pages. It adds no source bodies to those pages. A private journal can still contain a patch and other permitted evidence.

## Storage and recovery

- A task journal still has a 4 MiB byte budget. An ordinary frame still has a 768 KiB limit. Project selections above 512 files use metadata pages of up to 128 entries and 128 KiB each. Each page carries its starting index and the total count. NymCode stores the manifest path once, then restores it as the map key.
- The opener counts the encoded metadata, headers and checksums before creating the journal. It reserves 832 KiB for the prepared receipt, delivery and settlements. The projected receipt must also pass the usual headroom check. An oversized selection fails before NymCode dispatches a model request. Path length and task history affect capacity, so a file count alone cannot guarantee a fit.
- Pages immediately follow the start record and share its durability barrier. The normal physical sequence, previous-frame digest and checksum cover each page. Recovery reports a single logical start and its original event sequence. A missing, duplicated, mismatched, late or reordered page cannot produce a delivered receipt. A torn final frame keeps the task incomplete and preserves earlier pending effects.
- At commit, NymCode compares every decoded row with the corresponding entry in its frozen scope. It checks the full scope header before reusing that immutable map. A new reader rebuilds the complete map from disk. Both paths validate the task binding and delivery digest. The two-pass JSON hash counts bytes, then streams the canonical representation through a 16 KiB buffer. It produces the same value as the earlier serializer without allocating a second serialized project. Existing inline journals remain readable. A local digest detects corruption and cannot authenticate the author.
- The separate JSON Lines interface sends `scope_page` events to UI clients for large selections. The terminal event includes `scope_pages` counts and a null `scope` for those selections. Exported receipts still include the full scope.

## Reproduce

Use the project toolchain and a private temporary directory. The ordinary tests exercise a real 513-file project, an older inline receipt, corruptions with recomputed frame checksums, a lost effect acknowledgement and a selection that exceeds the available space.

```sh
cargo test --locked --bin nymcode store::project_journals
cargo test --locked --bin nymcode store::frames::tests
```

Run each 16 MiB case in its own process for meaningful high-water memory measurements. The commands below select the optimized test profile used for this probe.

```sh
export CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
cargo test --locked --release --bin nymcode store::project_journals::roundtrip_flat_project \
  -- --ignored --exact --nocapture
cargo test --locked --release --bin nymcode store::project_journals::roundtrip_nested_project \
  -- --ignored --exact --nocapture
```

Each fixture writes 8,192 distinct synthetic Python files of exactly 2,048 bytes. The nested case spreads them over 64 package trees. Both seal real files and exercise the journal writer, the long-chat space check, two live freshness checks, commit-time replay and an independent load. The tests require exact receipt equality and a complete scope.

The task remains deliberately partial. This probe exercises storage without running a model, guest or project command. It makes no claim about correctness of generated code, whole-agent latency or power-loss behavior on a physical disk.

## Linux smoke measurements

On 27 December 2026 we ran each layout in three fresh processes on a shared Linux x86-64 machine. The optimized NymCode 5.0.0-alpha.10 test binary used Rust 1.100.1, 16 code generation units and no cross-crate LTO. Each process created a fresh tree on tmpfs. Source files were warm by the time the journal opened. The timings exclude fixture setup, sealing and cleanup. A busy host and a small sample make these an engineering check only.

| Layout | Journal bytes | Open ms | Commit ms | Independent read ms |
| --- | ---: | ---: | ---: | ---: |
| Flat 1 | 2,631,290 | 29.261 | 176.469 | 53.489 |
| Flat 2 | 2,631,291 | 22.290 | 216.737 | 45.501 |
| Flat 3 | 2,631,290 | 16.538 | 222.516 | 44.239 |
| Nested 1 | 3,057,275 | 34.655 | 205.456 | 49.104 |
| Nested 2 | 3,057,275 | 42.190 | 276.388 | 64.075 |
| Nested 3 | 3,057,275 | 46.001 | 233.336 | 68.929 |

Each column below gives a process memory sample in KiB. PSS comes from Linux `smaps_rollup`. The approximate resident high-water mark (`VmHWM`) covers the full process including setup. The read keeps both the original scope and the independently restored copy alive.

| Layout | Before setup | After sealing | After opening | After commit | After read | Peak RSS estimate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flat 1 | 2,589 | 30,214 | 30,854 | 32,038 | 33,802 | 34,480 |
| Flat 2 | 2,589 | 30,202 | 30,842 | 32,026 | 33,796 | 34,476 |
| Flat 3 | 2,649 | 30,526 | 30,910 | 32,222 | 33,990 | 34,668 |
| Nested 1 | 2,585 | 33,734 | 34,310 | 35,554 | 35,922 | 36,600 |
| Nested 2 | 2,589 | 33,738 | 34,314 | 35,558 | 35,922 | 36,600 |
| Nested 3 | 2,585 | 33,852 | 34,364 | 35,490 | 35,926 | 36,600 |

The nested fixture crossed the [32 MiB investigation threshold](PRD.md) during sealing, before the journal opened. Both layouts crossed it with two independent receipts in memory. This test process includes the live 16 MiB source snapshot and a unit test runner. These readings cannot establish the idle or interactive footprint of the shipped binary.

An earlier implementation rebuilt a second file map during commit. We alternated three fresh runs of each test executable per layout. The median PSS increase between opening and committing fell from 2,952 to 1,184 KiB on the flat tree and from 1,676 to 1,244 KiB on the nested tree. The builds also differed in unrelated scanner code. Treat these figures as diagnostic observations. Host load varied enough to make speed comparisons unreliable.

The optimized journal test executable’s SHA-256 before the source sealing follow-up was `97c0d73ca2b1f148231a0faca4762a5f3e125f5e35ab2f1e0ee86ef7d8f19d61`.

## Source sealing follow-up

The earlier nested fixture crossed the process memory investigation threshold even before the journal opened. The seal held a separate set of lowercased names, cloned hex identities, sparse maps built in key order and a second full JSON representation for hashing.

The updated seal consumes the sorted selection, checks mixed-case aliases before reading, keeps file identities and digests as 32-byte values and bulk-builds the immutable maps. A fresh directory walk can borrow identical keys from the approved view. It still enumerates every directory, checks identities and modes, compares all source bytes and rejects unexpected members. The wire representation remains lowercase hexadecimal. Tests compare canonical manifest bytes, inventory membership, deletion-aware revisions, explicit read-only paths and post-approval changes.

Every compact selection used less than 26 MiB of process PSS after sealing. The 16 MiB of approved source is included. The overhead column subtracts that exact input size from median process PSS, retaining the cost of executable pages, metadata and allocator slack.

| Layout | Build | Min KiB | Median KiB | Max KiB | Median overhead KiB |
| --- | --- | ---: | ---: | ---: | ---: |
| Flat | prior | 30,271 | 30,335 | 30,407 | 13,951 |
| Flat | compact | 24,275 | 24,344 | 24,666 | 7,960 |
| Nested | prior | 33,799 | 33,870 | 33,998 | 17,486 |
| Nested | compact | 25,834 | 25,972 | 26,163 | 9,588 |

We ran the same two optimized tests above in 11 fresh processes per build per layout. The following samples show PSS in KiB after sealing and before the journal opened. Order alternated between the builds. The first six trials per build used normal scheduling. The last five used Linux CPU 0, shared with other work.

```text
Flat prior      30279 30404 30336 30282 30286 30350 30335 30407 30339 30275 30271
Flat compact    24275 24344 24404 24474 24666 24606 24275 24339 24407 24339 24279
Nested prior    33860 33923 33860 33998 33934 33870 33867 33799 33863 33931 33991
Nested compact  25844 25972 25834 25910 25974 25978 26163 26035 25903 26163 25843
```

The last five trials per build also measured processor time with `getrusage(RUSAGE_CHILDREN)`, one child at a time. Median total CPU for the whole fixture including setup and cleanup moved from 781 to 768 ms flat and 882 to 728 ms nested. Median independent read wall time in that subset increased from 57.8 to 60.6 ms flat and 64.7 to 69.2 ms nested. Timing varied substantially on the shared machine. These measurements support a memory reduction and leave the latency trade-off open. They do not cover an interactive model session.

The test executable hashes were `c812f76dd34d2708f34260de08c4d38213f55b56bd5094d0490f6a0b27debd32` before the change and `908930f7856ec6fd7b4626144f39031af90751a6d2a8849b99ade8fb893fe1ae` after it.

The [full project chat measurements](../evidence/development/project-turn/README.md) follow a real terminal question through search, a cited answer and independent receipt inspection across 101, 1,024 and 8,192 files. The peer is scripted.

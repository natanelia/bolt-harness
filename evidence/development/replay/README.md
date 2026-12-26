# What LLVM revealed about recovery

26 December 2026 · Linux x86-64 · offline development trials

Four separate uses of the same Rust journal reducer reached the release binary through generic instantiation. Passing the reader and callback by reference through common interfaces left **one definition**. The stripped musl binary shrank by **99,680 bytes (1.4%)**. The paired timing results were mixed. Peak process RSS at the median grew by 32 KiB on both recovery inputs. The smaller executable and single validation path are the reasons to keep this change.

| Linux checkpoint build | [Original](7a89d47.jsonl) | [Shared validator](0f7f646.jsonl) |
| --- | ---: | ---: |
| Revision | `7a89d47` | `0f7f646` |
| Stripped executable bytes | 7,144,520 | 7,044,840 |
| Controller LLVM IR bytes | 137,435,635 | 134,398,286 |
| `bh::store::validate_frames` definitions | 4 | 1 |
| Total IR bytes for those definitions | 3,331,811 | 1,153,954 |

The [LLVM indexer](../../../scripts/index_ir.py) counts text bytes in the named IR definitions. The linker, shared pages and execution paths determine how much code reaches disk and memory. Each build used the same Rust 1.100.1 toolchain, ThinLTO, checkpoint profile and 93 LLVM modules. Shared-host build times in these records are single observations.

## Paired trials

The [journal](share-journal.json), [history](share-history.json) and [repair and export](share-patch.jsonl) trials use 100 pairs per condition. Numbers in each cell are p50 and p95 in milliseconds. Journal and history use nearest ranks. Repair and export use the middle-pair median and nearest-rank p95.

| Operation | Original | Shared validator |
| --- | ---: | ---: |
| Recover a saved answer | 3.33 / 7.48 | 3.48 / 7.87 |
| Recover eight private edits | 25.31 / 42.70 | 24.73 / 42.61 |
| Ten newest of 10,000 tasks | 15.52 / 21.06 | 15.46 / 21.63 |
| Repair and export, 112,911 bytes | 22.85 / 31.43 | 22.57 / 31.45 |
| Repair and export, two distant edits | 28.49 / 36.30 | 27.03 / 34.82 |

The two journals contained three and eleven frames respectively. The large one exceeded 2 MiB. Each build read the same bytes in a new process. Recovery had to give the identical historical result without executing an effect or reviving grants. Corrupt sequence numbers, wrong predecessor digests, wrong checksums and two final-frame truncations had to withhold delivery. History ran with the source removed. Fresh insertion, a torn last record, restoration, changed ranking, timestamp ties and file removal were checked separately. The [export trial](../patch/README.md) independently checks the patches, receipts and selected bytes.

All fixtures, compiler captures and histories were local. The Xeon Platinum 8573C host has four CPUs of quota and 16 GiB of memory. The synthetic state was on a private RAM filesystem. Measurements include process startup and exclude fixture preparation. Cold disk reads, inference, guest execution, a user's actual projects and review are outside these trials.

Run from the repository root to check identities, pairing, samples, controls and reported distributions. The audit checks the saved records. It cannot authenticate who generated them or replace a new run.

```sh
d=evidence/development/replay
python3 -EsB scripts/check_replay_bench.py "$d/7a89d47.jsonl" "$d/0f7f646.jsonl" \
  "$d/share-journal.json" "$d/share-history.json" "$d/share-patch.jsonl"
```

## Decode receipts once

The second change decodes a prepared receipt from its JSON object directly. Internally tagged deserialization used to build a second tree of field values before assembling the typed receipt. The event prefix is a routing hint. The reader checks the full object and tag, including duplicate fields and trailing bytes. Valid older objects with whitespace, reordered fields and escaped tags still work. A positional array now fails. The latter case had been accepted by the generic decoder even when the journal format called for an object. The [recovery regression](../../../tests/checks/recovery.rs) rebuilds sequence numbers, checksums and predecessor digests to test the record itself.

The [new capture](e3dbd66.jsonl) at `e3dbd66` is 6,969,416 bytes, down 75,424 bytes from `0f7f646`. The controller IR totaled 131,336,441 bytes. New trials used the shared validator as their control. Compare each row within its pair. The small read and repair had slower p95s. The eight-edit result improved on this host. The data are insufficient for a general latency claim.

| Operation | Shared validator, ms | Direct decoder, ms | Median peak RSS, KiB |
| --- | ---: | ---: | ---: |
| [Saved answer](direct-journal.json) | 3.48 / 6.03 | 3.38 / 7.06 | 5,812 → 5,736 |
| [Eight private edits](direct-journal.json) | 25.40 / 38.44 | 24.04 / 36.57 | 6,592 → 6,548 |
| [Ten newest of 10,000](direct-history.json) | 17.92 / 28.37 | 17.90 / 26.57 | Unmeasured |
| [Repair and export, small](direct-patch.jsonl) | 16.87 / 24.78 | 16.07 / 30.17 | 5,812 → 5,736 |
| [Repair and export, 112,911 bytes](direct-patch.jsonl) | 26.81 / 39.88 | 26.57 / 40.05 | 6,196 → 6,120 |

```sh
d=evidence/development/replay
python3 -EsB scripts/check_replay_bench.py "$d/0f7f646.jsonl" "$d/e3dbd66.jsonl" \
  "$d/direct-journal.json" "$d/direct-history.json" "$d/direct-patch.jsonl"
```

## Stop encoding when the journal fills

In a [regression test](../../../src/store/frames.rs) the old writer serialized 256 chunks of escaped text despite exhausting its frame quota during chunk 128. At [`0396812`](0396812.jsonl) the writer stops on that chunk. The test also exercises a full journal, a sequence cutoff, the exact final byte and the complete wire representation. Every refusal during serialization leaves the file and chain unchanged. The [FrameBudget model](../../../formal/FrameBudget.tla) checks dispatch after a physical write or synchronization failure.

The first implementation grew the executable by 82,816 bytes to 7,052,232 bytes. The encoder used to compute a delivery digest and the encoder used to write frames now had different Rust types. LLVM emitted separate code. The extra checks were necessary for the bound. The code duplication warranted a separate trial.

| Operation | `e3dbd66`, ms | `0396812`, ms | Median peak RSS, KiB |
| --- | ---: | ---: | ---: |
| [Saved answer](bounded-journal.json) | 3.57 / 5.87 | 3.61 / 7.12 | 5,736 → 5,820 |
| [Eight private edits](bounded-journal.json) | 26.17 / 42.56 | 27.20 / 41.42 | 6,548 → 6,628 |
| [Ten newest of 10,000](bounded-history.json) | 19.22 / 29.32 | 18.29 / 26.14 | Unmeasured |
| [Repair and export, small](bounded-patch.jsonl) | 16.70 / 23.14 | 16.25 / 22.09 | 5,736 → 5,820 |
| [Repair and export, 112,911 bytes](bounded-patch.jsonl) | 25.18 / 39.76 | 25.34 / 32.10 | 6,120 → 6,204 |

```sh
d=evidence/development/replay
python3 -EsB scripts/check_replay_bench.py "$d/e3dbd66.jsonl" "$d/0396812.jsonl" \
  "$d/bounded-journal.json" "$d/bounded-history.json" "$d/bounded-patch.jsonl"
```

## Reuse the serializer and last read window

[`9b47a29`](9b47a29.jsonl) uses one bounded encoder for writing and computing the digest. After consuming the entire journal, the reader can transfer the allocation that held the final frame to the digest encoder. Any unread byte, even a torn tail, prevents this transfer. The [frame tests](../../../src/store/frames.rs) check pointer reuse, digest equality with the old serializer and preservation of both complete and torn tails. The writer still withdraws a delivery if the subsequent digest cannot be produced.

The executable fell from 7,052,232 to 7,006,632 bytes. In the eight-edit recovery test, the median peak fell 300 KiB and minor faults fell from 1,418 to 1,305. Timings improved for the large recovery and history, while the small read and some exports took longer.

| Operation | `0396812`, ms | `9b47a29`, ms | Median peak RSS, KiB |
| --- | ---: | ---: | ---: |
| [Saved answer](reuse-journal.json) | 3.74 / 6.99 | 4.05 / 7.05 | 5,820 → 5,772 |
| [Eight private edits](reuse-journal.json) | 26.08 / 38.26 | 24.05 / 33.75 | 6,628 → 6,328 |
| [Ten newest of 10,000](reuse-history.json) | 19.36 / 29.80 | 17.75 / 24.58 | Unmeasured |
| [Repair and export, small](reuse-patch.jsonl) | 16.64 / 28.12 | 15.06 / 23.27 | 5,820 → 5,772 |
| [Repair and export, 112,911 bytes](reuse-patch.jsonl) | 23.85 / 36.12 | 24.58 / 36.30 | 6,204 → 6,156 |

```sh
d=evidence/development/replay
python3 -EsB scripts/check_replay_bench.py "$d/0396812.jsonl" "$d/9b47a29.jsonl" \
  "$d/reuse-journal.json" "$d/reuse-history.json" "$d/reuse-patch.jsonl"
```

## Combined cost of the two writer changes

This independent run compares the decoder at [`e3dbd66`](e3dbd66.jsonl) with the bounded writer and buffer reuse at [`9b47a29`](9b47a29.jsonl). It uses 100 fresh pairs per condition. The executable grew 37,216 bytes. All the recovery controls and independent patch checks above still passed.

| Operation | Before, ms | After, ms | Median peak RSS, KiB |
| --- | ---: | ---: | ---: |
| [Saved answer](write-journal.json) | 3.56 / 6.12 | 3.50 / 7.60 | 5,732 → 5,772 |
| [Eight private edits](write-journal.json) | 28.96 / 40.90 | 27.00 / 43.14 | 6,548 → 6,328 |
| [Ten newest of 10,000](write-history.json) | 19.70 / 27.22 | 19.17 / 27.68 | Unmeasured |
| [Repair and export, small](write-patch.jsonl) | 19.29 / 34.28 | 18.14 / 28.00 | 5,736 → 5,772 |
| [Repair and export, 112,911 bytes](write-patch.jsonl) | 28.53 / 44.63 | 30.53 / 47.96 | 6,120 → 6,156 |

Median CPU time to recover eight edits fell from 28.37 to 25.99 ms. Median minor faults fell from 1,417 to 1,306. The larger source export used 24.95 ms of CPU, up from 24.41. Its median wall time increased 7%. Several p95s also rose. We retain the byte limit for predictable behavior when a journal fills. The measurements support a lower peak when recovering a large receipt on this host. Fast recovery of smaller records and exports remains workload dependent.

```sh
d=evidence/development/replay
python3 -EsB scripts/check_replay_bench.py "$d/e3dbd66.jsonl" "$d/9b47a29.jsonl" \
  "$d/write-journal.json" "$d/write-history.json" "$d/write-patch.jsonl"
```

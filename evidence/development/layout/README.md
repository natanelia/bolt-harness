# Which memory changed?

The [offline guest comparison](../engine/README.md#time-from-launch-to-a-checked-patch) showed a 716–780 KiB increase in the Rust controller’s median sampled peak PSS. A separate experiment with the same [earlier](../engine/17821ce.jsonl) and [later](../engine/00b09f3.jsonl) executables finds very different changes for interactive work.

## Local work

Linux x86-64, 100 pairs, warm filesystem cache. Medians in KiB. The last two columns partition PSS by the kernel’s backing classification. Executable mappings count the pages of the main program whose mapping has execute permission. Those pages overlap the file-backed column.

| Waiting for input after | Total PSS | Executable mappings | File-backed | Anonymous |
| --- | ---: | ---: | ---: | ---: |
| First terminal prompt | 2,688 → 2,832 | 2,062 → 2,206 | 2,560 → 2,700 | 128 → 132 |
| Previewing fee.py | 3,800 → 3,680 | 3,150 → 3,038 | 3,648 → 3,532 | 152 → 152 |
| Opening a separate agent task | 4,672 → 4,748 | 3,534 → 3,614 | 4,032 → 4,108 | 640 → 640 |
| Citing the matching line | 4,864 → 4,876 | 3,726 → 3,742 | 4,224 → 4,236 | 640 → 640 |

For these paths the largest changes are pages mapped from the binary. Anonymous memory, which includes the stack and much of the allocator’s working set, stayed within 4 KiB at the median. No guest, container client, model provider or sign-in ran in this experiment. Separate measurements are needed for guest checks.

The [driver](../../../scripts/bench_layout.py) alternates the two arms in randomized order, rotating eight identical copies of each executable to avoid sharing an executable inode with other sessions. Each sample starts a fresh plain terminal on a pseudoterminal and checks the selected file’s complete preview. A separate fresh controller searches 61 files, receives an exact reference to line 112 in `support/module59.ts`, then finishes and replays the receipt. The driver compares the grant, bytes, offsets and revision, checks for unexpected children and rechecks both source trees. [Raw samples](engine.jsonl) include the initial warm-up pair. They contain aggregate mapping statistics only.

The two samples of `smaps_rollup` and `smaps` are consecutive reads. Per-mapping PSS can round down. The audit permits 64 KiB of difference between the total and the sum of mapping classes. Page faults can bring in neighboring instructions, so these measurements cannot attribute every resident page to a specific function.

```sh
python3 -EsB scripts/bench_layout.py /path/to/old/bh /path/to/new/bh --copies 8 --cycles 100 --out sample.jsonl
python3 -EsB scripts/bench_layout.py --audit evidence/development/layout/engine.jsonl
(cd scripts && python3 -EsB -m unittest test_bench_layout)
```

## Memory while the private guest runs

Three more paired Python repairs on the same builds produced the same patch and observations. The [monitor](../../../scripts/bench_layout_guest.py) resumes draining each controller’s pipes after sampling its own memory counters roughly every 250 ms. It takes the highest PSS sample in each task and reports the median of the three samples per build. [Raw observations](guest-engine.jsonl) include every sample and the separate controller-reported numbers.

| KiB at the highest sampled PSS | Earlier | Later | Change |
| --- | ---: | ---: | ---: |
| Controller PSS | 4,780 | 5,556 | +776 |
| Executable mappings from the binary | 4,046 | 4,446 | +400 |
| Other mappings from the binary | 510 | 894 | +384 |
| All remaining mappings | 224 | 216 | −8 |
| File-backed PSS | 4,544 | 5,324 | +780 |
| Anonymous PSS | 236 | 232 | −4 |

The mapping classes and backing classes are two views of the same total. Most of the increase comes from pages mapped from the executable. The file itself grew by 15 KiB. Reaching different code and neighboring pages can easily cost more than that. This experiment does not separate instruction placement, page fault behavior and code newly used by the guest engine. Guest runtime, the daemon and Docker clients have their own memory costs. Short peaks between samples can be missed. The instrumented runs are for attribution only.

```sh
python3 -EsB scripts/bench_layout_guest.py --audit evidence/development/layout/guest-engine.jsonl
# Requires the pinned local guest and the bundled checkout fixture
python3 -EsB scripts/bench_layout_guest.py /path/to/old/bh /path/to/new/bh --pairs 3 --out guest.jsonl
```

## Aligning the memory samples

While screening alternate layouts, one startup sample totaled 4,180 KiB in the mappings after a 4,108 KiB rollup. Measuring the rollup last produced another disagreement, in the other direction. In that case it moved from 4,172 to 4,244 KiB and the mapping sum was 4,172 KiB. A prototype also called the sampler recursively during the first warm-up. It produced no complete pair.

Version 2 of both drivers reads a rollup on each side of the mapping scan. It records the initial PSS, uses the closing rollup for totals and backing, and tests whether the sum of mappings fits within the two readings with the existing rounding allowance. It takes both readings on every sample. Missing counters or an unexplained mismatch still fail the run. The two version 1 files above retain the original single-rollup check. The [audit tests](../../../scripts/test_bench_layout.py) include both orderings and inconsistent totals.

## Screening Linux function placement

Keeping related code together can reduce unrelated pages faulted in by an ordinary search. To isolate that decision, an offline release of `69b5fbf` retained its Rust objects. A second link using the same objects, the retained native archive and the original script reproduced the executable byte for byte. The 29 alternate scripts changed only section order and grouping, with no added runtime code. These links share a source identifier and were used only for development. They are ineligible for packaging.

The [compressed JSON Lines record](screen.jsonl.gz) starts with the source revision, scripts and executable digests. Each of the next 42 records identifies a series, completion status and the original ordered records. There are 32 complete short memory series, six command series and one guest series. Three incomplete or inconsistent memory series remain explicitly excluded. The warm-up within a complete run stays in its raw data. The [audit](../../../scripts/test_layout_screen.py) exercises all the records and each failure.

The first five layouts grouped modules. Later layouts also grouped generated decode functions. Three configurations went through additional CPU and wall-time trials on cores 2 and 3. The group named `xcl` kept local reads and searches away from most task-specific code. It reduced median peak RSS on both cores by 704 KiB on one small read and on a two-literal search. The focused question saved 416 and 412 KiB respectively. Version display cost 64 KiB more. The 95th percentile for the question rose on both cores. Guest repairs used 4,732 → 4,532 KiB median sampled controller PSS across three pairs. The unmodified link already used less than the earlier engine trial. The two series cannot be combined into a cumulative saving.

The selected [Linux script](../../../src/provider/pages.ld) uses the decode, tool and task groups from that trial with an unused matcher removed. The other two short-listed candidates, `compact` and `stack`, had inconsistent effects on read and search time. The screen informed selection. Use fresh builds for validation.

```sh
(cd scripts && python3 -EsB -m unittest test_layout_screen test_bench_layout)
```

## Two fresh builds

Both [control](69b5fbf.jsonl) and [trial](1b9e012.jsonl) were built from Git with the checkpoint feature on Linux x86-64. The trial changes the release linker script. It grows the binary by 224 bytes. Both captures verified 94 LLVM IR modules with LLVM 23.1.5. The control was identical to the original executable in the screen. The host used Rust 1.100.1, Linux 6.18.64, a Xeon Platinum 8573C, a four-CPU quota and 16 GiB of RAM. The two compilations overlapped. Command trials started after both finished.

**Memory fell on source and repair work.** The largest relative change in [100 local pairs](placement.jsonl) was a 15.8% reduction after the preview. The same two builds completed [three paired Python repairs](guest-placement.jsonl) in private guests. Numbers below are median controller PSS in KiB. The guest measure selects the highest observed sample per repair. Local measures select a single waiting point. Six of 808 local samples, including warm-ups, changed PSS during collection. All passed the bracket check.

| Observation | Earlier | Later | Anonymous, earlier → later |
| --- | ---: | ---: | ---: |
| First plain prompt | 2,836 | 2,772 | 128 → 128 |
| After preview | 3,624 | 3,052 | 152 → 152 |
| Awaiting first agent action | 4,756 | 4,244 | 640 → 640 |
| After cited search | 4,884 | 4,564 | 640 → 640 |
| While awaiting guest checks | 5,816 | 5,560 | 228 → 228 |

**How the executable was installed mattered.** The in-place control in the guest trial reported 5,816 KiB. Its byte-identical counterpart during the screen reported 4,732 KiB. The mapped pages differed. These observations do not establish the kernel mechanism. To check sensitivity to this, we repeated the command comparison with eight independent files per arm. The command driver verifies their bytes before and after the experiment.

Each cell below gives median wall time / p95 in ms from 200 paired launches per command on that CPU. Each arm used a fresh process, warm filesystem caches and a single warm-up per command. The table retains the initial tests in place and the repetition using copies. Each sample includes CPU, minor faults, context switches and the peak RSS from `wait4`. The help pages matched across the builds. Every series checked exact reads, matches, the referenced answer and unchanged source. A live revision includes file identity, so it is compared within each series. All four series shared the same fixture content and private answer identity.

| Install and CPU | Version | Read | Search | Focused answer |
| --- | ---: | ---: | ---: | ---: |
| [In place, 2](placement-2.jsonl) | 1.19 / 3.19 → 1.19 / 3.24 | 2.14 / 4.58 → 2.18 / 4.43 | 2.44 / 4.63 → 2.31 / 4.47 | 3.31 / 6.18 → 3.33 / 6.57 |
| [In place, 3](placement-3.jsonl) | 1.61 / 3.27 → 1.48 / 3.27 | 2.84 / 4.90 → 2.68 / 5.12 | 2.72 / 5.21 → 2.78 / 5.04 | 3.88 / 7.08 → 3.89 / 6.38 |
| [Copies, 2](copies-2.jsonl) | 1.30 / 3.71 → 1.47 / 4.16 | 2.86 / 5.87 → 2.56 / 5.24 | 2.78 / 5.79 → 2.84 / 5.35 | 4.05 / 7.68 → 3.88 / 7.28 |
| [Copies, 3](copies-3.jsonl) | 1.68 / 3.72 → 1.58 / 3.46 | 2.77 / 4.55 → 2.85 / 4.51 | 2.78 / 4.86 → 2.72 / 4.78 | 4.02 / 6.35 → 4.24 / 6.50 |

On both CPUs with independent copies, median peak RSS changed by +64 KiB for version, −704 KiB for read, −704 KiB for search and −448 KiB for the focused answer. In-place peaks had a different baseline. Elapsed time was mixed across cores. The shared host also handled unrelated development commands during parts of these trials.

In [600 paired private fixes and inverse exports](patch.jsonl) on RAM-backed scratch, the six median peak RSS measurements fell by 256–260 KiB. Median combined time fell on five cases, but increased on the smallest patch from 15.52 to 15.84 ms. The CRLF p95 increased from 33.34 to 39.44 ms. These workloads check scripted text edits and verified inverse patches. They omit inference and human review.

Keep this as a Linux preview memory change. The data do not support a general speed claim or qualification under the PRD. Release evaluation needs independent projects, other machines and comparable storage conditions.

```sh
python3 -EsB scripts/bench_commands.py "$NEW" --control "$OLD" --cpu 2 --cycles 200 --copies 8 --out commands.jsonl
python3 -EsB scripts/audit_commands.py commands.jsonl
python3 -EsB scripts/bench_patch.py --audit evidence/development/layout/patch.jsonl
(cd scripts && python3 -EsB -m unittest test_layout_screen test_bench_layout)
```

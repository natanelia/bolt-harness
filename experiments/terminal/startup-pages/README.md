# What added 44 KiB at the first prompt?

[The archived samples](recorded.json) account for the entire increase with file-backed executable pages. Across 300 pairs of first screens, PSS attributed to executable code went from 330 to 374 KiB. Data and other file mappings together stayed at 578 KiB. The plain prompt used 60 KiB of anonymous PSS on both builds.

| Linux x86-64 · warm filesystem | Alpha.7 | Alpha.8 |
| --- | ---: | ---: |
| Executable file size, bytes | 7,479,872 | 7,524,384 |
| Executable segment size, bytes | 6,039,220 | 6,079,284 |
| First file offset in executable segment | `0x140000` | `0x141000` |
| Exclusive upper file offset | `0x7026b4` | `0x70d334` |
| Resident pages before the final 64 KiB window | 80 | 80 |
| Resident 4 KiB pages in that window | 3 | 14 |
| PSS of that window in KiB, last page shared | 10 | 54 |
| File-backed PSS in KiB | 896 | 940 |
| Total PSS in KiB, plain `bh` | 956 | 1,000 |

In a [separate residency probe](probe.json), all 24 first-prompt samples had 80 earlier executable pages and a resident final page also mapped in a neighboring segment. The 11 extra pages account for the difference. This localizes the change to the last part of the executable. It cannot identify which instruction or kernel read caused the pages to become resident. The samples are consistent with Linux bringing in nearby pages on a fault. Process sharing and the kernel affect file-backed PSS.

## Can entry point placement recover those pages?

The [candidate](boot.patch) places C runtime startup code by the interactive Rust code. [ELF inspection](elf.jsonl) confirmed a 70,512-byte increase in the interactive section and an entry point in that section. File size fell by 64 bytes. The [build record](record.json) and [checker identity](bound.json) tie this to one change from the Linux alpha.8 release.

**Leave the release layout unchanged.** Prompt PSS stayed at 1,000 KiB. The first preview grew by 64 KiB in the plain editor, as did PSS during a separate local request. The effects on prompt and preview times differ. There is no consistent improvement across the three commands.

| Observation · 100 matched pairs each | Alpha.8 | Trial |
| --- | ---: | ---: |
| [Plain first prompt](welcome.jsonl), p50 / p95 ms | 0.502 / 1.717 | 0.621 / 2.089 |
| [Plain first preview from launch](continuous.jsonl), p50 / p95 ms | 2.066 / 4.507 | 1.820 / 4.272 |
| First preview PSS, plain editor, KiB | 1,876 | 1,940 |
| [Plain chat prompt before input](layout.jsonl), KiB | 2,284 | 2,284 |
| Separate process awaiting a decision, KiB | 4,328 | 4,392 |
| Same process after a cited observation, KiB | 4,780 | 4,844 |

Each build used eight independent binary copies on a shared Linux 6.18.64 Xeon Platinum 8573C with four CPUs of quota and affinity 2 and 3. Trials used the same scripted input, selected source and expectations. The layout and editor probes exercise different paths. Prompt sampling and uninterrupted preview timing are separate. No guest or inference charge.

An initial diagnostic build requested a linker map. Zig rejected `-Map` before producing an executable. Removing that diagnostic option let the existing release command run. The ELF check reads the linked file directly.

## Replay and reproduce

From the source root with Python 3.11+ on Linux, replay the saved measurements. These commands launch no controller.

```sh
D=experiments/terminal/startup-pages
python3 -EsB scripts/bench_welcome.py --audit "$D/welcome.jsonl"
python3 -EsB scripts/bench_welcome.py --audit "$D/continuous.jsonl" --continuous
python3 -EsB scripts/bench_layout.py --audit "$D/layout.jsonl"
```

Set `A7` and `A8` to the two official preview executables for Linux x86-64. [The observer](prompt_pages.py) checks their pinned bytes against the archived evidence. Its optional second mode launches the two executables in synthetic terminals, with one warm-up and four measured pairs per command across two binary copies. It records only presence counts for the executable mapping. It stores no addresses, memory contents or physical frame identifiers. Do not use these instrumented observations for timing.

```sh
python3 -ISB "$D/prompt_pages.py" "$A7" "$A8"
python3 -ISB "$D/prompt_pages.py" "$A7" "$A8" --observe
```

Apply the trial patch to a disposable tree at the revision in `record.json`. Use a clean target with the recorded checkpoint profile, Rust 1.100.1, Zig 0.14.1 and `cargo-zigbuild rustc --bin bh --offline --locked --release --target x86_64-unknown-linux-musl --features checkpoint -- --emit=llvm-ir`. Set `TRIAL` to the resulting executable. Run the following back in this checkout.

```sh
python3 -ISB "$D/check_boot.py" "$A8" "$TRIAL"
taskset -c 2,3 python3 -EsB scripts/bench_welcome.py "$A8" "$TRIAL" --copies 8 --cycles 100 --out prompt-new.jsonl
taskset -c 2,3 python3 -EsB scripts/bench_welcome.py "$A8" "$TRIAL" --copies 8 --cycles 100 --continuous --out preview-new.jsonl
taskset -c 2,3 python3 -EsB scripts/bench_layout.py "$A8" "$TRIAL" --copies 8 --cycles 100 --out layout-new.jsonl
```

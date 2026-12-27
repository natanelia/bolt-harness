# Shortening a fresh, cited answer

On the same warm checkout Bolt took a median 441 ms from Enter to an answer across 8,192 files, down from 553 ms in this trial. The first request reached the peer after 192 ms, down from 255 ms. Each answer had to cite the correct line in a file outside the initial 24 paths. This is an interactive **controller** experiment with an authenticated scripted peer. It excludes real model inference, human review and network latency.

## How it changed

- `sealed` starts at `5b154d0`, after the [first experiment](../project-turn/README.md). Rerunning a control matters. This machine was less busy in this series.
- `raw` compares a byte digest to an immutable byte digest during revalidation. It skips per-file formatting.
- `leaf` adds the Linux descriptor-relative file reader. It checks the type, size and link count before opening, verifies descriptor metadata before and after reading and checks that the original name still identifies the same file. The portable fallback is unchanged.
- `defer` at `0206818` removes two whole-tree reads on this route. The first action or disclosure still needs a fresh check. A prepared, non-deliverable read-only result can validate the evidence against the sealed bytes. Actual delivery still revalidates the project before and after syncing. The intervening revision also retains a recovery hold on incomplete direct saves, a path this fixture never uses.

## Results

Each pair gives median / p95. First request and ready-to-type times start at the same Enter keypress. PSS is a periodic sample of the controller alone and can miss peaks. CPU is quantized in 10 ms ticks on this host.

| Files | Build | First request (ms) | Answer ready (ms) | CPU (ms) | Peak PSS (KiB) | Read calls, median |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 101 | sealed | 5.0 / 7.1 | 11.8 / 15.6 | 0 / 10 | 6,768 / 6,960 | 2,176 |
| 101 | raw | 5.0 / 7.8 | 11.5 / 15.4 | 0 / 10 | 6,820 / 6,952 | 2,176 |
| 101 | leaf | 4.7 / 7.0 | 11.2 / 15.2 | 0 / 10 | 6,684 / 6,816 | 2,176 |
| 101 | defer | 4.3 / 5.6 | 10.2 / 12.7 | 0 / 10 | 6,684 / 6,812 | 1,772 |
| 1,024 | sealed | 31.9 / 38.5 | 71.1 / 86.5 | 60 / 80 | 7,440 / 7,568 | 20,644 |
| 1,024 | raw | 29.5 / 37.1 | 67.5 / 78.9 | 60 / 70 | 7,496 / 7,624 | 20,644 |
| 1,024 | leaf | 27.5 / 35.7 | 63.1 / 91.9 | 50 / 70 | 7,424 / 7,552 | 20,644 |
| 1,024 | defer | 24.2 / 32.5 | 55.6 / 69.5 | 50 / 60 | 7,408 / 7,536 | 16,548 |
| 8,192 | sealed | 255.1 / 326.3 | 553.3 / 740.3 | 550 / 720 | 14,272 / 14,404 | 164,061 |
| 8,192 | raw | 230.6 / 325.2 | 529.4 / 670.8 | 520 / 670 | 14,392 / 14,520 | 164,061 |
| 8,192 | leaf | 227.7 / 305.4 | 501.1 / 644.8 | 490 / 640 | 14,256 / 14,384 | 164,061 |
| 8,192 | defer | 191.6 / 253.3 | 440.9 / 574.8 | 430 / 560 | 14,260 / 14,388 | 131,293 |

The largest size saved 32,768 read calls per turn. Process counters include cached and unrelated reads and do not measure physical disk traffic. There was no meaningful peak memory change at this size. This test is about latency within Bolt, not a comparison with other agents.

## Reproduction

Linux x86-64 6.18.64, Xeon Platinum 8573C, CPU affinity 0–3, Rust 1.100.1, Python 3.12.14, warm tmpfs, 512-byte filler files. The terminal starts in Read only with a fresh store for each question. One warm-up and 100 rounds at each size with all four builds in seeded random order. Each receipt, scope, citation, secret omission, binary identity and checkout was checked. Every capture contains host and cgroup information, raw timings and executable fingerprints.

Use a clean archive of `5b154d0` for each intermediate build and apply the corresponding `raw.diff` or `leaf.diff` with `git apply --unidiff-zero`. Both deltas are from the same control. We compared the reconstructed Rust sources with the trial directories. Build each tree with `CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 cargo build --offline --release --locked --features checkpoint`. These are development profiles. For a new run pass `--arm NAME EXECUTABLE` four times to `scripts/bench_project_chat.py` with `--files N --width 512 --cycles 100 --out NEW.jsonl` under `taskset -c 0,1,2,3`.

Recompute the tables using the archived script version.

```sh
for n in 101 1024 8192
do
  python3 -IB scripts/bench_project_chat.py --audit "evidence/development/guard2/guard2-$n.jsonl"
done
```

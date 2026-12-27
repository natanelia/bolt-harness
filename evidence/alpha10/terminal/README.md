# Bolt alpha.10 terminal measurements

This preview brings a conversation layout, an inline command menu, a multiline composer and a customizable status line to the terminal. The new design costs a little more to open. It also sends more bytes to clear and restore the placeholder. Appending an ordinary ASCII character still sends a single byte.

## Typing into an empty project

Linux x86-64, Intel Xeon Platinum 8573C, Linux 6.18.64, four CPUs of quota, Python 3.12.14. A fresh controller started for each observation, with warm host caches and no model or project execution. Both releases used the static musl target, checkpoint feature, rustc 1.100.1, Zig 0.14.1 and cargo-zigbuild 0.25.1. The alpha.10 executable is from `aad14c0`. The LLVM verifier accepted [98 modules](llvm.json). Both binary hashes and the host samples are in [typing.json](typing.json).

Each geometry has one excluded warmup pair and 100 measured pairs. Values below are median / p95 in milliseconds. Ready ends after the complete composer and cursor arrive. Key intervals end at the PTY read that completes the expected cells. The driver checks cursor position, content, paste mode, idle repaint and restoration. These measurements exclude a terminal emulator’s paint time, SSH latency, long output and model calls.

| Terminal | Release | Ready | First key | Next ASCII key |
| --- | --- | ---: | ---: | ---: |
| 80×24 | alpha.9 | 0.504 / 1.983 | 0.072 / 0.412 | 0.058 / 0.195 |
| 80×24 | alpha.10 | 0.587 / 1.756 | 0.104 / 1.005 | 0.063 / 0.544 |
| 120×30 | alpha.9 | 0.514 / 3.008 | 0.078 / 0.713 | 0.061 / 0.380 |
| 120×30 | alpha.10 | 0.627 / 7.184 | 0.108 / 0.894 | 0.068 / 0.415 |
| 40×12 | alpha.9 | 0.521 / 1.882 | 0.073 / 0.316 | 0.054 / 0.178 |
| 40×12 | alpha.10 | 0.621 / 4.313 | 0.103 / 0.960 | 0.064 / 0.346 |

At 80×24 the opening grew from 552 to 1,045 bytes. The five inputs (first letter, append, backspace, retype, clear) grew from 21 to 131 bytes. The median first key wrote 39 bytes in alpha.10 and one byte in alpha.9. The command history stays in terminal scrollback. These measurements do not establish an advantage against a different harness.

## Memory and first read

The typing harness sampled median ready PSS of 1,712 KiB for alpha.9 and 3,096 KiB for alpha.10 on the original executables. The [separate startup study](welcome.jsonl) used eight independent executable copies per arm, a fresh 90×24 terminal, and 100 measured pairs per invocation (`bh`, `bh chat`, `bh tui`). The following are medians for direct `bh` launches in that study.

| Stage | Release | PSS, KiB | File-backed, KiB | Anonymous, KiB |
| --- | --- | ---: | ---: | ---: |
| Prompt | alpha.9 | 1,072 | 1,016 | 56 |
| Prompt | alpha.10 | 1,560 | 1,496 | 64 |
| First checked read | alpha.9 | 1,952 | 1,848 | 100 |
| First checked read | alpha.10 | 2,240 | 2,136 | 104 |

Within the eight-copy trial, 480 of the 488 KiB increase at startup was file-backed. The anonymous portion grew by 8 KiB. Comparing the absolute totals between fixtures is sensitive to executable layout and page residency. Neither study sampled an active guest, provider or local inference workload.

A [continuous run](continuous.jsonl) kept memory probes out of the timed path from process launch through authorizing and viewing a local source file. For `bh` it took 1.322 / 2.600 ms on alpha.9 and 1.395 / 2.799 ms on alpha.10. The few microseconds of apparent differences on individual stages are noisy. The initial development trial paired a dynamically linked GNU build with static alpha.9. We reran with matched targets for the figures above.

## Behavior checks

- [Nine picker groups](statusline.json) cover persistence, narrow screens, consent for Git metadata, unknown metrics and cancellation. [Eleven sign-in scenarios](login.json) ran offline without approving a login.
- The [scripted local provider](local-goal.json) exercised 17 paths that stopped before dispatch. The accepted read-only request returned a citation. An edit with no applicable test produced a private, unverified proposal. The checkout stayed untouched.
- The [stale-link guest check](lanes.txt) reproduced the original failure and passed all six required cases on the private patch. It used the bundled fixture and two isolated guest runs. A separate first attempt at the guest integration tests hit a disk limit. After confirming no containers remained and moving the temporary build cache, both integration tests passed. No real account, live model or developer acceptance was measured.

## Replay the measurements

From the repository root, use Python 3.12. The audits check recorded data without starting any coding agents.

```sh
python3 -ISB scripts/bench_typing10.py --audit evidence/alpha10/terminal/typing.json
python3 -EsB scripts/bench_welcome10.py --audit evidence/alpha10/terminal/welcome.jsonl
python3 -EsB scripts/bench_welcome10.py --continuous --audit evidence/alpha10/terminal/continuous.jsonl
```

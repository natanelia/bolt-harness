# Five CLIs on Linux x86-64

On 26 December 2026, Bolt completed `--version` in a median **2.388 ms** and `--help` in **2.853 ms**. Codex took **14.263 ms** and **14.481 ms** respectively. The ratio of Codex to Bolt medians was 5.97 for version and 5.08 for help. Bolt had the lowest median time and peak resident memory for both flags on this machine.

The CLI commands produce different amounts of text. This offline trial covered process launch through exit. Interactive readiness, file search, model latency and repair quality were outside its scope. We used [Bolt revision c7e005d](c7e005d.jsonl), the first Linux x86-64 alpha.7 test build. Later builds can report the same version with different bytes.

The separate [MCP compatibility check](MCP.md) shows which offline commands actually requested a tool list and which only displayed saved settings.

## Results

Each row has 100 successful measured processes. Percentiles are the 50th and 95th sorted observations. Each output was plain UTF-8 text. The byte counts include line endings.

### `--version`

| CLI | Output | Bytes | p50 ms | p95 ms | p50 peak KiB | p95 peak KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Bolt | stdout | 17 | 2.388 | 7.925 | 3,812 | 3,812 |
| Codex | stdout | 26 | 14.263 | 30.707 | 8,064 | 8,064 |
| Claude Code | stdout | 22 | 19.471 | 37.637 | 36,208 | 36,320 |
| Antigravity | stdout | 6 | 338.100 | 618.951 | 202,932 | 205,384 |
| Pi | stdout | 7 | 720.532 | 1,140.538 | 96,496 | 98,896 |

### `--help`

| CLI | Output | Bytes | p50 ms | p95 ms | p50 peak KiB | p95 peak KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Bolt | stdout | 5,556 | 2.853 | 7.131 | 4,192 | 4,192 |
| Codex | stdout | 5,860 | 14.481 | 35.586 | 8,320 | 8,320 |
| Claude Code | stdout | 22,829 | 83.140 | 165.544 | 77,884 | 78,204 |
| Antigravity | stderr | 4,247 | 354.268 | 579.947 | 202,952 | 204,936 |
| Pi | stdout | 11,191 | 867.456 | 1,171.105 | 103,800 | 105,928 |

## Measurement boundary

The [driver](../../../scripts/bench_cli.py) ran ten combinations of tool and flag in each round. One warm-up round appears as cycle 0 in the [raw results](commands.jsonl) and is excluded from the percentiles. Each subsequent block of ten rounds randomized the order with seed 806475 and balanced each position and each preceding combination within rounds. The driver required exit 0, the expected stream and output format, and identical output bytes across repetitions of each combination. It capped each pipe at 128 KiB. The archive retains byte counts and SHA-256 digests for the help text.

Each launch used a fresh `bwrap --unshare-all` sandbox with empty tmpfs mounts for home, working directory and temporary files, no host account or project, and no external network. The driver connected stdin to `/dev/null` and drained both output pipes. It set `TERM=dumb` and `NO_COLOR=1`. The JSONL header records the offline settings for Pi and Claude Code. Each invocation started with empty application caches, including the Node compile cache. Host file pages could remain warm. There was no sign-in or model call.

The [C++ launcher](../../../scripts/measure_child.cpp) ran **inside** each sandbox. Its monotonic clock starts immediately before `fork` and stops when `wait4` returns. That covers `execv`, runtime startup, argument handling, output writes and exit. Sandbox construction, launcher compilation and startup, output validation, and terminal rendering are outside the interval. Peak memory is Linux `ru_maxrss` from the same child wait. This high-water estimate cannot measure shared-page attribution, combined process-tree memory or steady-state use. The launcher emits counters on the final stderr line. That line is excluded from the output sizes above.

The shared host ran Linux 6.18.64 on an Intel Xeon Platinum 8573C with Python 3.12.14. CPU affinity was 0–3, with a four-CPU cgroup quota and a 16 GiB memory limit. Other work included Rust compilation. Seven cgroup periods were throttled and no OOM kills were recorded during the trial. Pressure samples were unavailable. This is a single host and a single run.

## Executables and provenance

The [first JSONL record](commands.jsonl) identifies every executable and driver by SHA-256. It also pins the Pi dependency tree, Node, bubblewrap and shared libraries. The driver compared the inputs again at the end of the run.

| CLI | Version | Launch inside the sandbox |
| --- | --- | --- |
| Bolt | 5.0.0-alpha.7 | `/app/bh` from the checkpoint-enabled `x86_64-unknown-linux-musl` build |
| Codex | 0.172.0-alpha.2 | `/app/codex` from the installed `/opt/codex/bin/codex` |
| Claude Code | 2.1.358 | `/app/claude` from the Linux x64 native package |
| Google Antigravity | 1.6.4 | `/app/agy` from the archive member `antigravity` |
| Pi | 1.12.0 | `/app/node /pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js` with Node v24.22.3 |

The npm registry signatures and archive integrity values were checked for Claude Code and Pi. Google's [Linux manifest](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json) supplied Antigravity's expected SHA-512. The archive matched it. The following SHA-256 digests identify the downloaded archives.

| Package | Archive SHA-256 |
| --- | --- |
| [Claude Code Linux x64 2.1.358](https://registry.npmjs.org/@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-2.1.358.tgz) | `2da49c7c61ec87f27789f9f2e0cbd40b39a1dffa156f10df74c3e674cd83368a` |
| [Antigravity Linux x64 1.6.4](https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.4-4620199824064512/linux-x64/cli_linux_x64.tar.gz) | `67034c90fbd89a50bf474a1031c2aef8a4af9233ee9bab085a103636cd417ff0` |
| [Pi coding agent 1.12.0](https://registry.npmjs.org/@earendil-works/pi-coding-agent/-/pi-coding-agent-1.12.0.tgz) | `a5fc1fe385c0860780dac88ae5cd94282b099ec5da7ee397b11582de5713bf12` |

Pi used a separate npm project with the downloaded tarball as a local dependency. `npm install --ignore-scripts` produced a lockfile with SHA-256 `67c346272064e56d3b4542cad91aab2a8d4aad4f872aea1188279a24d7717c1f`. Registry resolution can change, so compare the installed tree digest as well.

## Audit or repeat

From the repository root, recompute the summary and validate the complete record sequence without launching any CLI.

```sh
python3 -EsB scripts/bench_cli.py --audit evidence/development/cli/commands.jsonl
```

To repeat with trusted local files, use a fresh output path and set the paths below. The Pi entry must be inside the staged npm tree shown above. The driver requires Linux x86-64, bubblewrap with user namespaces, g++ with C++23 support, and the shared libraries listed in the header.

```sh
taskset -c 0,1,2,3 python3 -EsB scripts/bench_cli.py --cycles 100 \
  --bolt "$BH" --codex "$CODEX" --agy "$AGY" --claude "$CLAUDE" \
  --pi "$PI_ENTRY" --node "$NODE" --out commands-new.jsonl
```

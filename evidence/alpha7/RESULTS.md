# Bolt 5.0.0-alpha.7

26 December 2026 · [Build 53bdf00](platforms/builds.jsonl) · Rust · Linux x86-64 measurements

**Two patches passed the original four tests.** One could leave a shopper with a negative bill. [Compare the two changes](../../website/checkout.html) or [audit the three extra checks](pricing/README.md). This example shows why a result needs the exact contract, the candidate revision and a record of what changed.

## Try the agent

From a Linux x86-64 single-platform package with Python 3.11+, run the [offline checkout walkthrough](../../docs/ADDONS.md).

```sh
python3 -EsB scripts/check_agent_addons.py ./bh
```

The local model replies are scripted. The agent reads the selected code, uses the configured handbook and cites the calculation. The second request repeats the exercise with no add-ons selected. It must stop without invoking the handbook. The [terminal walkthrough](offline/README.md) also tests interactive and detached review.

| Capability | Tested boundary |
| --- | --- |
| [MCP](../../docs/MCP_CLIENT.md) | As a client, one fixed read-only request through a trusted Unix launcher. As a [server](../../docs/MCP_QUICKSTART.md), Bolt exposes selected local tools over stdio. Bolt, Codex, Pi and Claude Code reached cited answers in the offline test. Antigravity was checked for registration, listing and removal. |
| [Code Mode](../../docs/CODE_MODE.md) | A restricted JavaScript subset can compose up to eight approved reads. It has no general shell or writes. |
| [Extensions](../../docs/EXTENSIONS.md) | A selected pack supplies named, reviewed read-only programs. An extension cannot create an MCP grant. |
| [Skills](../../docs/SKILLS.md) | The agent receives the explicitly selected `SKILL.md` as advice. Permissions and the independent checker stay fixed. |

## Trace one repair

The [recorded checkout repair](offline/repair.json) used two local scripted model requests, one handbook call and one private change. A voucher could pay for shipping. Before the correction a 3,000-cent voucher on 2,400 cents of goods reduced the whole bill to zero. The [one-line patch](offline/checkout.patch) preserves the 550-cent delivery fee. A separate `bh check` ran the same four Python tests on the exported diff. Both tasks kept the checkout unchanged. Human review is pending.

| Single recorded task | Wall time | First eligible candidate | Longest measured operation | Controller peak sampled PSS |
| --- | ---: | ---: | --- | ---: |
| `bh fix` | 37.802 s | 37.798 s | Baseline reproduction · 24.857 s | 6,224 KiB |
| `bh check` | 18.138 s | 18.136 s | Candidate check · 9.779 s | 5,948 KiB |

The guest work dominated this small example. These measurements include concurrent build activity. They exclude human review, do not establish typical latency and cannot measure a live model. Controller PSS excludes the emulator, guest and fixture peer. No paid request was made. The receipt leaves the cost of external local compute unknown.

- [Stale lane links](lanes/README.md) exercise the same checker on a scripted correction and a supplied diff. The two wrong patches each failed four of six examples. A changed revision stopped before execution.
- [Real project execution](guest/README.md) passed Python and JavaScript in both conditions. TypeScript reached a combined execution or output limit during compilation. With the compiler idle all three completed. Both outcomes are retained.
- [Interruption and recovery](offline/stop.json) cover eight MCP denial, interruption or uncertain-result cases and 24 subsequent opens without repeating the request.

## What got faster or smaller

- [Terminal measurements](terminal/README.md) show the most repeatable change. Grouping hot Linux code on fewer pages reduced empty-prompt median PSS from 2,044 to 956 KiB. Both 100-pair and 500-pair runs showed the same reduction. Launch latency moved in both directions. In one 500 MiB output flood, p95 echo for 100 probes was 88 µs. All 100 probes share that one flood.
- [Five-CLI trials](cli/README.md) measure signed-out commands and first screens. Four tools also performed repeated byte-checked reads and edits using scripted local providers. The median time to source evidence for one 2,204-byte file was 10.25 ms for Bolt, 272.57 ms for Claude Code, 446.23 ms for Codex and 1,124.19 ms for Pi. Antigravity had no matched offline model route in the trial.
- [Search and large reads](files/README.md) separate the warm terminal, Codex’s local command executor and direct tools. For 4 MiB in a single file, the median grouped search took 7.88 ms against 59.22 ms for the Codex command with four-thread ripgrep. With 8,192 files holding the same amount of source, Bolt took 180.82 ms and Codex took 108.88 ms. For eight excerpts from a 32 MiB file, Bolt took 56.19 ms, Codex with sed took 99.46 ms, and direct sed took 51.47 ms.
- [Code Mode](terminal/code-mode.jsonl) used two scripted decisions and 1,082 wire bytes for a dependent search and read. The separate tool path used three and 1,590 bytes. Median process time fell from 14.794 to 14.043 ms, while p95 rose from 28.350 to 34.430 ms. A decision saved is no guarantee of a faster result.

[Explore the distributions](../../website/measurements.html) · [Replay the comparison](../../docs/FILE_TOOLS.md#run-the-short-diagnostic-without-a-client) · [Rust build time](../development/build/README.md)

## Check the evidence

On Linux, run these from a trusted full package. The recorded comparison never starts the other CLIs. Omit `--binary ./bh` in a source-only archive.

```sh
./compare.sh --recorded
python3 -EsB scripts/check_alpha7.py --binary ./bh
```

The audit checks consistency, including known failures. It cannot authenticate a publisher, reproduce an external service or replace a fresh run. The [bounded formal checks](../../formal/README.md) cover 45 models and 14,337 states, 523 mutations, 306 witnesses and 234 states from 20 replay files. A matching trace cannot prove all behavior of the Rust code or its dependencies.

## Release limits

See [native validation](../../docs/NATIVE_VALIDATION.md) for the five CLI packages, [LLVM output](../../docs/LLVM.md) for 589 modules from six targets and [implementation status](../../docs/STATUS.md) for open work.

Linux x86-64 is the native test host. Linux ARM64 and Windows builds have compatibility evidence. The macOS universal build was cross-compiled and inspected. Native validation on those systems, live ChatGPT and Bedrock access under the chosen account, production costs, a 48-hour soak and the independent field pilot are outstanding. Host publication remains disabled. The release is unsigned.

# NymCode alpha.10 offline CLI lab

> This historical study measured the original Bolt executable. NymCode labels identify the project in this guide. A new build requires fresh measurements.

**Historical study.** In alpha.11, use `./compare.sh --recorded-alpha10` to replay these results. The [new comparison](CLI_LAB11.md) uses its own controller and observations. The remaining instructions refer to the original alpha.10 source package.

This study measures the Linux CLI work surrounding an agent turn. It asks how soon a developer sees a usable editor, how much memory is resident at that point, and how quickly the CLI can retrieve exact evidence or deliver an exact edit when a local fixture supplies the decisions. No language model runs. The study cannot rank model quality, costs, token use, account performance or whole-product effectiveness.

**This is a new alpha.10 measurement path.** The [alpha.9 archive](../evidence/alpha9/cli/README.md) and its historical report remain separate. The runner reads pinned identity headers from that archive. It never uses the old timing rows in a new result.

## Replay the comparison

Run `./compare.sh --recorded` from this checkout or an extracted package on Linux with Python 3.11 or newer. The short report verifies the records before printing the table. In a checkout the audit checks the archived controller inputs, native build and checker. In an extracted package it checks `BUILD.json` and the bundled source. A damaged package record stops replay. No clients, accounts or compilers are needed. Pass `--recorded-alpha9`, `--recorded-alpha8` or `--recorded-alpha7` for a historical table.

## Verify a source package

Use Python 3.11 or newer on Linux. From a freshly extracted alpha.10 source distribution with the study included, run either command. Both read the original observations and check the recorded build. Neither starts a CLI, compiler, provider, network connection or guest.

```sh
python3 -IB scripts/cli10_report.py
python3 -IB scripts/cli10_report.py --json > ../nymcode-cli-report.json
```

The JSON report includes per-endpoint quantiles, same-round differences, raw series digests, provider protocols, controls, package and launcher identities, host details, exclusions and measurement limits. The table uses the same checked results. Keep any generated report outside the evidence directory.

A source checkout can use the distribution metadata staged by the packager.

```sh
python3 -IB scripts/cli10_report.py --build "$STAGING/BUILD.json"
```

The input directory is fixed at `evidence/alpha10/cli`. It must contain exactly `plan.json`, `receipt.json`, `commands.jsonl`, `terminal.jsonl`, `pss.jsonl`, `read-task.jsonl` and `edit-task.jsonl`. Keep the matching scripts and fixtures, the five original alpha.9 identity headers in their existing JSONL files, and the complete packaged source tree. A checkout without recorded alpha.10 observations cannot produce this report.

The release check recomputes the checker identity from the packaged source, policy, guest profile and image pin. It joins this identity and the Linux x86-64 executable size and SHA-256 in `BUILD.json` to all five verified series. A missing file, mismatched checker, partial sample set or smoke run stops the report before it prints a comparison. No native executables are required. With source alone, the checker can establish consistency with the recorded executable identity. Checking the bytes of a distributed executable separately requires that file and an independently trusted reference.

## Run once, then measure

Use the prepared Linux x86-64 lab image with bubblewrap, GCC 14, system Python 3.13 for workers, procfs and user namespaces. The host driver needs Python 3.11 or later. All sandboxed launches use the original drivers. They bind individual distribution files, create empty homes and workspaces, clear the environment, drop capabilities and isolate networking. Scripted providers run inside the same fresh namespace as the CLI, over loopback or a local Unix socket. There is no need for tokens, cloud credentials, provider configuration, network access or a sign-in.

Set `WORK` to the private lab directory, and `NYMCODE` to the trusted alpha.10 Linux executable. The package directory defaults to `/opt/codex`. Use `--codex DIR` during capture to select a different copy of the same distribution. The stage contains the following inputs.

```text
$WORK/clis10/agy
$WORK/clis10/claude
$WORK/clis10/pi/package-lock.json
$WORK/clis10/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js
/opt/codex/bin/codex
/opt/codex/runtimes/codex-primary-runtime/dependencies/node/bin/node
```

Keep the entire Pi module tree and the Codex package companion files present. The driver checks their digests and the Pi lockfile before launching any CLI. It never installs packages or invokes an official CLI directly on the host. A different binary, launcher build, synthetic user mapping or system library can invalidate this pinned experiment. Use the matching lab image. Do not edit the old archive to accommodate another host.

From the repository root, run the simulated controls and one integration smoke. The output directory must be new. Keep shell redirections and notes outside it.

```sh
python3 -EsB -m unittest discover -s scripts -p 'test_revision3_cli.py'
python3 -IB scripts/revision3_cli.py --smoke --binary "$NYMCODE" --stage "$WORK/clis10" --out "$WORK/cli-smoke"
python3 -IB scripts/revision3_cli.py --smoke --audit "$WORK/cli-smoke"
```

The smoke excludes one warm-up, measures one cycle and suppresses ranking. It cannot pass a 100-round replay. To run the full study, stop competing builds, use a stable release binary and preserve the matching driver revision. Plan roughly an hour on the lab host. Keep the same CPU assignment throughout the five series.

```sh
python3 -IB scripts/revision3_cli.py --binary "$NYMCODE" --stage "$WORK/clis10" --out "$WORK/cli-100"
python3 -IB scripts/revision3_cli.py --binary "$NYMCODE" --audit "$WORK/cli-100" --json > "$WORK/cli-100-report.json"
```

Replay launches nothing. Omit `--binary` on replay to check the recorded identity without a local copy. Before publishing, compare the reported NymCode SHA-256 with the actual release artifact. The alpha.10 version string alone does not identify a particular build.

## How to read the results

Each condition uses 100 measured fresh launches per eligible CLI after one excluded warm-up. The original drivers randomize balanced orders. The OS can retain file pages. Fixture setup and launcher compilation precede the measured intervals. The text report shows nearest-rank p50 and p95 in milliseconds and MiB. Machine-readable values retain nanoseconds and KiB, and include same-round differences for file tasks.

| Series | Evidence required | Comparable endpoints |
| --- | --- | --- |
| Commands | Clean exit, expected version, complete help text on the expected stream, identical output throughout | All five CLIs, fork through exit |
| First screen | Recognized controls on the bounded 120×40 terminal grid | NymCode and Pi reached editors. Codex and Antigravity reached sign-in. Claude Code produced an offline warning. Each type has its own row |
| PSS | A separately sampled, stable process set with proportional memory measured at recognition | Compare editor memory only for NymCode and Pi. Missing samples withhold the affected CLI's percentiles |
| [Read](BENCH_READ_TASK.md) | All 2,204 source bytes at the provider, the correct label, an unchanged source and clean exit | NymCode, Codex, Claude Code and Pi. Report time to evidence, answer and exit separately |
| [Edit](BENCH_EDIT_TASK.md) | The exact intended change with the second occurrence preserved and clean exit | Same four. Report result and materialized artifact separately. NymCode must also supply a checked private patch and inverse |

The first-screen study observes the first PTY read containing the registered controls. It submits no prompt, cannot establish key echo or screen paint, and cannot equate sign-in with an editor. The runner scopes alpha.10's new NymCode greeting, composer and keyboard hints to this study. All other marker sets and the original drivers remain intact. The [interaction study](FLOOD_CHAT.md) covers real input separately.

The file fixtures use different native tools and transports. NymCode receives two scripted decisions on the edit, preserves the checkout, checks the original and candidate and exports the private change. Its peers receive three decisions and edit a disposable file directly. Codex may report fallback metadata for the synthetic model. The report counts those occurrences. Antigravity has no matching tested offline provider for file tasks. FX has no unambiguous registered identity or offline adapter. Neither absence is a zero or a failed model response.

The closest control is the eligible non-NymCode peer with the **lowest measured median** for that endpoint. All ties remain visible, with the p95 in the same arm's row. Only a complete 100-round replay selects controls. This descriptive selection supplies no confidence bound or significance test. A single scripted workload cannot establish superiority on unseen projects.

RSS is the per-launch Linux wait4 high-water mark. It can reflect a reaped child and omits the separate NymCode export. PSS includes sampled visible helpers in a separate recognition run. Sampling can miss transient children and peaks. Process sharing and ambient machine pressure can affect both statistics.

## Identity and failure handling

Pi 1.12.0 uses the historical launcher and Node v24.22.3. Its separately installed dependencies have a different digest even though both trees contain 17,784 entries. There is no basis for claiming identical historical Pi installations.

| Input | SHA-256 |
| --- | --- |
| Restaged Pi modules, 125,199,813 bytes | `fdded3dc5b8f94f2c3ffc659a2f126579ad0b399a947bc9212b47e697dc37fee` |
| Restaged Pi lockfile | `51cef62c150e087850f3745a285c036f4628c4deca88f51e061825c400a1f6dd` |
| Historical Pi modules, 125,199,837 bytes | `9558eccd76b8e0c3350106fe133a0b0e73afb88aefa8201490165d25ec90a9db` |

The new plan pins the NymCode executable, Python sources, C++ sources, worker code, fixtures, Pi installation and terminal markers. Each raw JSONL series supplies the measured CLI package hashes, compiled launcher, sandbox inputs, environment, ordered samples, summaries and integrity digest. The final receipt binds all five files to one plan and a recomputed result. The current local provider and edit worker replace the archived alpha.9 worker identities for new trials only.

An unavailable required PSS sample yields a partial report and exit 5. Other failures stop collection, preserve earlier rows and write a sanitized failure marker when possible. A crash may leave only a prefix. Replay rejects failed, incomplete, mixed, changed or wrongly sized attempts. Keep every attempt and disclose failures. There is no resume that can splice selected rows into a successful run. Digests detect ordinary corruption and mismatches. They do not establish independent authorship.

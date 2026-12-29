# NymCode alpha.12 offline CLI study

> This historical study measured the original Bolt executable. NymCode labels identify the project in this guide. A new build requires fresh measurements.

The study compares the work NymCode, Codex, Claude Code, Antigravity and Pi do around a model call. It separates first screen, memory at that screen, time to obtain exact source evidence and time to collect a usable patch. The [study notes](../evidence/alpha12/STUDY.md) identifies the controller and scope. The [release checks](RELEASE12_CHECKS.md) tie the recorded results to the Linux x86-64 build.

## Replay without a model or an installed CLI

In a source checkout or developer package on Linux with Python 3.11 or newer, use the following commands. No account, API key or network is needed.

```sh
./compare.sh --recorded
python3 -ISB scripts/revision3_cli.py --audit evidence/alpha12/cli --json
python3 -EsB scripts/report_files10.py --alpha12
```

The first command checks all seven files against the frozen executable and checker. When present it also checks `BUILD.json`. A damaged package cannot silently fall back to checkout results. The second command shows the detailed CLI records and same-round differences. The third replays the [file workloads](FILE_TOOLS.md#replay-the-packaged-five-cli-comparison). Keep the comparison files together. Their hashes detect ordinary corruption and accidental mixing. Authenticating the publisher requires a separate trust mechanism.

To examine the previous release use `./compare.sh --recorded-alpha11`. That command always reads the [historical series](CLI_LAB11.md), including in a new package. The `--recorded-alpha10`, `--recorded-alpha9`, `--recorded-alpha8` and `--recorded-alpha7` selectors retain their earlier definitions.

## How to read the results

- The editor, sign-in screen and offline warning let you do different things. The terminal observation stops at the controls for that client. Memory is sampled on a separate launch and includes visible helpers. Short-lived peaks can be missed.
- On the read task a scripted provider waits for all 2,204 source bytes. Time to evidence, answer and exit are separate. This task measures client overhead on the fixed protocol.
- On the edit task NymCode uses two decisions and peers use three. NymCode checks a private patch and exports it. The artifact timer includes collection after exit. The independent grader checks both the requested change and a nearby behavior after collection.
- Antigravity has no matching tested offline file-task adapter. A missing row cannot be interpreted as zero time, a failed answer or inferior quality. No unidentified FX client is substituted.
- The peers use a local socket or isolated loopback and scripted responses. No live provider, reasoning latency, billing, cache entitlement or developer review was measured.

## Repeat the full experiment

Use the [same prepared offline lab](CLI_LAB10.md#run-once-then-measure). Set `NYMCODE` to the checked [Linux x86-64 controller](../evidence/alpha12/platforms/README.md). The other packages retain their approved pins. The recorded run shared CPU time with other processes. Use a quiet system for any isolated repeats and disclose the different conditions. The one-round smoke test only checks setup. Run the 100-round experiment separately in a fresh directory.

```sh
taskset -c 0,1 python3 -EsB scripts/revision3_cli.py --smoke \
  --binary "$NYMCODE" --stage "$WORK/clis10" --out "$WORK/cli12-setup"
taskset -c 2-4 python3 -EsB scripts/revision3_cli.py \
  --binary "$NYMCODE" --stage "$WORK/clis10" --out "$WORK/cli12"
python3 -EsB scripts/revision3_cli.py --binary "$NYMCODE" --audit "$WORK/cli12" --json
```

Use the [original registration](../scripts/revision3_cli.py) for interpretation. Never fill an interrupted series with rows from a second run. Keep setup losses and any incomplete attempts alongside the new evidence.

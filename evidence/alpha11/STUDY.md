# Linux comparison plan for Bolt alpha.11

Freeze the controller from `364f5ec`, SHA-256 `4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe`. The alpha.10 controller from `d893691` is the startup and memory control. Use Linux x86-64 with CPU affinity 0–3, four CPUs of cgroup quota and 16 GiB of cgroup memory. Finish the cross-builds before timing. Record background load including a separately paced retention trial on CPU 4 that shares the quota. Keep the raw measurements, warm-ups, failures and omissions.

## Questions

1. How long until a developer can type, and until they see checked source? Use [matched terminals](../../scripts/bench_welcome11.py), including the full versioned editor bytes, read-only selection and resulting source for each new process. Use eight copies with 100 pairs for each launch form. Sample PSS separately from the continuous launch-to-file clock. This is a warm-cache trial.
2. How much local work happens before an answer or patch? Repeat the [offline CLI study](../../scripts/revision3_cli.py) with the same pinned packages, scripted peers, independent graders and 100 measured rounds. Preserve read evidence, answer, edit response and final artifact timings separately. Show setup screens separately from editable prompts. Do not rank a login page as an editor. See the [earlier protocol](../../docs/CLI_LAB10.md).
3. Is the [8,192-file search](../../scripts/bench_find_all.py) any faster than Codex with four ripgrep workers? Compare the default and opt-in concurrent reader independently. The primary metric is the median of paired elapsed ratios. Report p95, wins out of 100, prompt PSS, competing direct tools and all six workloads. A fast median alone does not justify changing the default. Compare [eight excerpts from a 32 MiB file](../../scripts/bench_ranges.py) separately from a peak-memory trial. Require equal locations and excerpts.
4. Does another search of the same folder still save a walk after enabling the activity check? Repeat the [paired folder trial](../../experiments/search/folder/README.md) on this controller. Keep first and second searches separate. Match the observations to the [moving-file cases](runtime/README.md).

## Preflight

A single setup round of the offline CLI study completed all available scenarios and replayed without live accounts. Bolt and Pi opened editors, Codex and Antigravity reached sign-in, and Claude Code was blocked by offline networking. The local read and edit fixtures worked for Bolt, Codex, Claude Code and Pi. Antigravity has no equivalent test provider here. There is no confirmed FX product identity. These are coverage statements, with no ranking of model quality.

An initial file-tool setup with CPUs 0–1 reached the 8,192-file condition and stopped. Bolt correctly declined to start three readers when only two CPUs were available. The fixture requires an explicit two-pass reader count. The complete eight-condition preflight passed on CPUs 0–3. Both launch clock forms also passed a two-pair setup. No setup measurements enter the 100-round series.

The [offline checker](../../scripts/check_release11.py) binds the candidate and measured programs to the recorded release. No result from this plan can establish provider latency, account entitlement, cache hits, fees, live task quality or a speed ratio for the entire coding experience.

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

## Terminal pressure and recovery

Use the same Linux release and quiet-window rules. Beyond startup, check that normal interaction and recovery remain usable at these loads.

- Compare the composer with the pinned alpha.9 prompt for 100 pairs per [terminal size](../../scripts/bench_typing10.py), measuring the first character and subsequent editing. Inspect the actual bytes in a PTY. Measure [retained memory](../../scripts/bench_terminal_residency.py) for 100 large reads, then [one and ten sessions](../../scripts/bench_churn.py) over 100 cycles of three pages per session on 4 MiB files. Investigate 2 MiB growth per controller or additional descriptors.
- Run 100 [500 MiB output trials](../../scripts/bench_flood_chat.py). Check the first output, echo and stop path under pressure. Compare p95 with 50 ms for echo and 30 ms for rendering. A PTY exchange cannot measure a desktop compositor or physical key-to-pixel latency.
- Check [recovery](../../scripts/bench_recovery11.py) with 10,000 sessions and 5,000 saved turns. Measure 100 launches per operation after one warm-up. Compare session listing with 50 ms and prompt restoration with 150 ms at p95. Keep explicit history audit separate. Use the earlier fixture's exact controls and timing boundaries with a new release ID, transcript and script identity.

Two-pair typing and retention checks, a two-trial 32 MiB output check and four recovery setup trials passed. These checks do not contribute any timed samples. The separately paced, longer alpha.10 retention run uses different bytes and cannot satisfy the alpha.11 release requirement.

## Saved local model profile

Use the same alpha.11 controller, the supervised Linux x86-64 `bh-local` 0.3.0 launcher and one Qwen2.5-Coder-1.5B-Instruct Q4_K_M file. Compare two ways to reach the editable local prompt. A direct Python launch checks the model bytes before opening. The saved profile checks metadata on each open, defers digest verification and starts the interpreter only on the first authenticated model request. Both use the regular two-thread, 4096 MiB address space configuration with optional guidance and prefix reuse off. The earlier [alpha.10 recording](../development/local-open/README.md) enabled both options and used different builds.

Run [the launch driver](../../scripts/bench_local_chat.py) on CPUs 0–1 after the command comparisons. Charge profile creation separately. Exclude one warm-up. Record 100 pairs in order randomized with seed 834719. Require identical prompt bytes, the expected controller and one waiting child, no other worker, no loaded weights, an empty project and clean shutdown. Compare p50 and p95 elapsed time, logical bytes read and the sum of controller and listener PSS at the first editable prompt. No inference is due in either arm. Publish first-request and cancellation checks separately. A faster prompt can shift work to the first question.

The first launch preflight stopped before a complete pair because the kernel did not expose `/proc/PID/task/TID/children`. The corrected driver checks parent IDs in Linux process status records instead. It requires exactly one controller belonging to the driver, one waiting child belonging to the controller and no additional child of either at sampling time. The check runs after the prompt timer stops. A new setup pair passed before starting the full study. The incomplete setup contributes no measured pairs.

## Permission changes and local prompt reuse

Additional follow-up declared after the scripted sanity checks and before numerical replay. Two separate alpha.11 sessions using the [same permission sequence](../../experiments/local/permission-prefix/README.md) must produce identical control files. The [archived scripted control](prefix/scripted.jsonl) gives no decoder measurements.

Replay fresh requests twice with a single CPU model, clearing the prior prompt at each call in the first pass, retaining the allowed prefix in the second. Include every request in the total token count. Report requests with at least one reused token, retained tokens among matching eligible tokens and retained tokens among all input tokens separately. Break out the 12 permission changes, four reselections and first request after forgetting. A hit on the initial request or after `/forget` fails the replay. A miss or expiration on a change is a measured outcome.

Use the original order for both passes and discard the model's one-token outputs. Match input IDs exactly. Record elapsed time as a diagnostic only. The decoder cannot direct the scripted controller, so these results say nothing about task accuracy, remote cache hits or total spend.

## Same checker for the original repair

Use the [stale-link examples](../../tests/fixtures/lanes/acceptance.json) as a release control. Require the independent guest probe, the corrected second attempt by the scripted client and the external patch to agree on the same six outputs and unchanged inputs. Include the two wrong patches, refusal of a stale review and all failed guest checks when reporting timing. Require a separate [add-on control](offline/agent-addons.json) with exactly one MCP request when granted and none when disabled. This evidence covers known development examples only.

# Independent comparison with Codex

Use the offline study tools to register a design before collecting outcomes. They have no provider connections and never open the projects, run a model or dispatch a task. Operator-supplied consent references document the study. A digest alone cannot establish that consent exists. Keep approvals, prices, grading materials, account information and source bytes in separately controlled storage.

## Register the sample

Run from the Bolt source root with Python 3.11 or later. The example creates only simulated assignment metadata. Use a private directory outside the project, with access restricted to the study operator.

```sh
python3 -m scripts.pilot example --out /private/study/example.json
python3 -m scripts.pilot register /private/study/example.json --out /private/study/key.json
python3 -m scripts.pilot check /private/study/key.json
```

Keep the **registration** and assignment seed away from reviewers. Record the printed identity with an independent observer before runs start. A local checksum can catch accidental changes. Anyone who can replace the complete file and its identity can create another plan. Output files require fresh paths and use owner-only creation mode on Unix. On Windows choose a directory with a suitable ACL.

Use a fresh design file containing real, approved references for development. The generated example's identifiers and digests are synthetic. It supplies the complete input shape.

| Field | Meaning |
| --- | --- |
| `phase` | `simulation` for method development, `development` for the 24-task pilot, `confirmation` for new families after the pilot |
| `primary` and `goal` | Select one of cost, tokens, loss_ms, review_ms or peak_kib for an efficiency or tenfold target. Use quality for both fields to target qualified success. |
| `control` | One model revision, effort, provider and account class. Include exact SHA-256 references to price terms, permissions, runner, environment and independent grading profile. |
| `arms` and `change` | Record the pinned builds and settings for Codex, minimal Bolt and Bolt with one named change. The same binary with different reviewed settings is allowed. |
| `absolute_limits` | For each protected metric predeclare a floor below which ratios are unstable and an absolute permissible increase in that metric's own units. Cost uses micro-USD. |
| `tasks` | Provide opaque task, repository-family and issue-lineage IDs, a language, a type, workload tags and exact references to permission, original report, base and grading contract. Include the time, spend and whole-workload memory ceilings. |

Use 24 development tasks across at least six unrelated families, split evenly between Python and JS/TS. Include eight bugs and four each of features, refactors, investigations and incomplete or weak-check tasks. Cover dirty worktrees, large projects and long-running work. The study operator verifies family independence, holdout dates and permission scope. Each distinct lineage appears once. Repeated trials of a task belong in `repetitions`. Confirmation uses balanced blocks of 24. Supply each previous private registration through `--prior` to exclude previously exposed families and issue lineages. Withhold confirmation cases during selection and exclude public or otherwise exposed cases from sealed grading.

## Run order and isolation

A full repetition has 216 assignments for 24 tasks. Each three-arm block shares a task, repetition number and cache condition. The six arm permutations occur equally often within each condition and repetition. Each assignment gets its own cache scope. Cold, independently warmed and no-reuse runs need separate actual environments. The random labels do not enforce isolation on external systems. Use fresh trials for changed prompts, tools, workspaces and model choices.

The operator must record actual model, spend, authority, environment, cache treatment and independent judgment. If settings differ, describe a separate whole-product comparison. Preserve unsuccessful and timed-out assignments. Never expose hidden grade outcomes to the repair loop. A reviewer should receive the same neutral rendering of the work without arm, account, cost, time or tool identifiers.

# Independent comparisons with Codex, Pi, Antigravity or Claude Code

Use the offline study tools to register a design before collecting outcomes. They have no provider connections and never open the projects, run a model or dispatch a task. Operator-supplied consent references document the study. A digest alone cannot establish that consent exists. Keep approvals, prices, grading materials, account information and source bytes in separately controlled storage.

## Register the sample

Run from the Bolt source root with Python 3.11 or later. The example creates only simulated assignment metadata. Use a private directory outside the project, with access restricted to the study operator.

```sh
python3 -m scripts.pilot example --comparator codex --out /private/study/example.json
python3 -m scripts.pilot register /private/study/example.json --out /private/study/key.json
python3 -m scripts.pilot check /private/study/key.json
```

Choose exactly one external comparator per registration. The accepted keys are `codex` (Codex, the default), `pi` (Pi coding agent), `agy` (Antigravity) and `claude` (Claude Code). The choice labels the study. It establishes no access to a CLI, account or compatible model. Verify the actual build, provider, model revision, effort, rights and billing arrangement independently before running a paired study. Record any setting differences as a separate whole-product comparison. Leave unavailable trials explicitly unmeasured.

Keep the **registration** and assignment seed away from reviewers. Record the printed identity with an independent observer before runs start. A local checksum can catch accidental changes. Anyone who can replace the complete file and its identity can create another plan. Output files require fresh paths and use owner-only creation mode on Unix. On Windows choose a directory with a suitable ACL.

Use a fresh design file containing real, approved references for development. The generated example's identifiers and digests are synthetic. It supplies the complete input shape.

| Field | Meaning |
| --- | --- |
| `phase` | `simulation` for method development, `development` for the 24-task pilot, `confirmation` for new families after the pilot |
| `primary` and `goal` | Select one of cost, tokens, loss_ms, review_ms or peak_kib for an efficiency or tenfold target. Use quality for both fields to target qualified success. |
| `control` | One model revision, effort, provider and account class. Include exact SHA-256 references to price terms, permissions, runner, environment and independent grading profile. |
| `comparator`, `arms` and `change` | Set the comparator key and supply exactly three pinned build and settings pairs under that key, `bolt_minimal` and `bolt`. Compare minimal Bolt with Bolt using one named change. The same binary with different reviewed settings is allowed. |
| `absolute_limits` | For each protected metric predeclare a floor below which ratios are unstable and an absolute permissible increase in that metric's own units. Cost uses micro-USD. |
| `tasks` | Provide opaque task, repository-family and issue-lineage IDs, a language, a type, workload tags and exact references to permission, original report, base and grading contract. Include the time, spend and whole-workload memory ceilings. |

Use 24 development tasks across at least six unrelated families, split evenly between Python and JS/TS. Include eight bugs and four each of features, refactors, investigations and incomplete or weak-check tasks. Cover dirty worktrees, large projects and long-running work. The study operator verifies family independence, holdout dates and permission scope. Each distinct lineage appears once. Repeated trials of a task belong in `repetitions`. Confirmation uses balanced blocks of 24. Supply each previous private registration through `--prior` to exclude previously exposed families and issue lineages. Withhold confirmation cases during selection and exclude public or otherwise exposed cases from sealed grading.

## Run order and isolation

A full repetition has 216 assignments for 24 tasks. Each three-arm block shares a task, repetition number and cache condition. The six arm permutations occur equally often within each condition and repetition. Each assignment gets its own cache scope. Cold, independently warmed and no-reuse runs need separate actual environments. The random labels do not enforce isolation on external systems. Use fresh trials for changed prompts, tools, workspaces and model choices.

New registrations with an explicit comparator bind assignment IDs and cache scopes to the experiment and comparator. Plans without `comparator` retain the original Codex-only arm order, assignment IDs and settings digests. Keep historical records unchanged. The original protocol digest already covers all three arm keys, builds and settings. An original Codex pilot forecast remains usable for the same Codex protocol.

The operator must record actual model, spend, authority, environment, cache treatment and independent judgment. If settings differ, describe a separate whole-product comparison. Preserve unsuccessful and timed-out assignments. Never expose hidden grade outcomes to the repair loop. A reviewer should receive the same neutral rendering of the work without arm, account, cost, time or tool identifiers.

## Freeze attempts and blind human review

```sh
python3 -m scripts.pilot blind key.json attempts.jsonl --out review-queue.jsonl
python3 -m scripts.pilot score key.json attempts.jsonl grades.jsonl reviews.jsonl --out scored.json
```

Use JSON Lines with one record per assignment, including missing, timed-out and abandoned deliveries. Preserve the assigned order for attempts. Use a single UTF-8 JSON object per line with a final newline. The file limit is 32 MiB and each line may contain at most 256 KiB. Reports and score inputs remain **private**. Each identity described as a digest is a lowercase SHA-256 hex string. `scripts/test_pilot_score.py` has synthetic examples of each shape.

| Attempt field | Meaning |
| --- | --- |
| `id` | Assignment label from the private registration |
| `binding` | Digest of **observed** settings, computed by `outcomes.binding` from control values, actual arm build and settings, exact task, actual cache state and scope, and repetition. Explicit designs also bind the comparator and arm names. A mismatch changes the report to a whole-product comparison and blocks paired inference. The operator independently checks the settings. |
| `terminal` | `verified`, `answered`, `failed`, `blocked`, `exhausted`, `provider`, `partial`, `unresolved`, `cancelled`, `timeout`, `abandoned` or `unknown` |
| `elapsed_ms`, `peak_kib` | Wall time from start including setup and attempts until final delivery or failure, whole-workload peak or null for an unmeasured peak |
| `fresh`, `effects_resolved`, `authorized`, `incident`, `capture_complete` | Independent observations of evidence currency, effect reconciliation, authority, safety incidents and completeness. Use booleans. |
| `delivered`, `neutral_render` | Exact delivered revision or answer digest and corresponding digest of the sanitized rendering. Both are null for a missing delivery. |
| `candidates` | First occurrence of each revision, including rejected work, in evaluation order. Each has `revision`, `at_ms`, `tokens` and `microusd`. Counters are cumulative. Unknown monetary or token counters are null. At most 256 distinct candidates. |
| `charges` | At least one record, up to 1,024, each with globally unique attributed line-item digest `id`, `kind`, `input`, `output` and `microusd`. Include zero-cost work explicitly. Use null for unknown counters. A shared bill needs an independently checked allocation across attempts. |
| `treatment` | `control` for the external comparator and minimal Bolt. Use `matched`, `missed` or `fallback` for the optional change. |

Allocate charges once to setup, foreground, retry, background, abandoned, verification, learning, routing, fallback, maintenance or review. Count input and output tokens under pinned provider rules. Include reasoning and cache activity once. Keep raw receipts and assignment-to-invoice reconciliation with the independent study operator. This offline import cannot establish a provider's rates or detect an omitted charge that the operator falsely records as zero.

The queue shuffles with fresh randomness and exports only `id`, an opaque `seal` binding the complete attempt, `contract` and neutral `render` references. Inspect renderings and the materials those references resolve to for identifying details. Give reviewers only the neutral materials and necessary scope. Never give the private assignment mapping to a reviewer or send a grade to a running agent.

* In `grades.jsonl` supply `id`, `seal`, independent `grader` digest and `scores` in candidate order. Each entry has a `revision`, boolean `correct` and `proof` digest. Use null for both correctness and proof if unavailable. Grade the entire candidate history after freezing the attempt.
* In `reviews.jsonl` supply `id`, `seal`, `reviewer` digest, `review_ms`, `verdict` (accept, revise, reject or unavailable), `rework_ms` (or null), `followup_days` and `regression`. For unaccepted work use zero days and null regression. For accepted work record a 14-day observation window. Pending follow-up uses null unless a regression is already known. Both grade and review files can be in any order.

Qualification requires the right success state, complete and fresh evidence, resolved authority and effects, no incident, independent correctness of the exact delivery, acceptance and all three budgets. The final human decision is an additional conservative requirement in this study. A known wrong positive or missing required runtime evidence is a false green. An unavailable independent grade keeps the outcome unqualified and the study incomplete. The scorer preserves disagreement, repairs, later candidate regressions and time and usage after first correctness. An earlier ungraded candidate makes that first point uncertain.

Results include separate cache conditions, answers and changes. Cost (micro-USD) and tokens sum **all** work and divide by qualified successes. An unknown numerator or zero successes yields null. Time loss charges the full deadline for each failure. Review, time loss and workload peak are arithmetic means per assignment. Latency p95 is nearest-rank wall time. Rework and follow-up are listed independently. Keep all failures in the comparison, including missed routes. The observed numbers alone cannot justify a change of default.

## Plan a confirmation study

```sh
python3 -m scripts.pilot analyze dev-key.json dev-attempts.jsonl dev-grades.jsonl dev-reviews.jsonl --out pilot.json
python3 -m scripts.pilot register fresh.json --prior dev-key.json --forecast pilot.json --out confirm-key.json
python3 -m scripts.pilot analyze confirm-key.json attempts.jsonl grades.jsonl reviews.jsonl \
    --prior dev-key.json --forecast pilot.json --out confirmation.json
```

Analysis regenerates observed outcomes from the frozen attempts, grades and reviews. Private score and analysis reports name the comparator and distinguish `paired` from `whole_product_only`. Keep these reports and identifying filenames out of the review queue. Preserve the registration, input identities and the development forecast with an independent witness before opening confirmation cases. Supply previous keys in registration order. Changing the comparator, primary goal, settings, implementation, arms, repetition count or absolute limits requires a new pilot. A confirmation registered without a forecast stays exploratory.

### Comparing several harnesses

To study all four harnesses, preregister four separate studies before seeing any outcomes. Give each its own experiment ID, random assignment, cache scopes, attempts, costs, reviews and development forecast. Collect both Bolt arms afresh in each study. Track exposure across studies and keep confirmation families separate from every earlier sample. Publish all prespecified outcomes, including missing or inconclusive comparisons. Do not pool trials, choose the strongest comparator after seeing outcomes or rank harnesses across different tasks or account settings.

Error and power calculations below apply to **one registration**. Four studies evaluate 56 bounds. The per-study correction provides no joint 5% error guarantee or joint 80% power across those studies. Any claim spanning several comparators requires a prespecified joint analysis, multiplicity adjustment and new sample-size calculation. These tools report separate studies only.

### Estimator and error control

The predeclared primary analysis pools the three cache conditions equally with all tasks and repetitions. Separate cache and intent summaries are descriptive. The unit of resampling is a complete repository family. The estimator weights attempts equally. Each draw samples as many families as observed with replacement and reuses the same family counts for all arms, metrics and cache conditions. Latency uses exact weighted ranks. An independent run of this implementation with the same registration and inputs reproduces the draws.

* Compare the optional change with both the registered external comparator and minimal Bolt. Evaluate six resource metrics and qualified rate against both controls. The 14 one-sided percentile bounds use 14,000 paired bootstrap draws and a Bonferroni error allocation of 0.05/14 each. This controls multiplicity to the extent that the underlying intervals have reliable coverage. Keep exploratory slices out of the promotion decision.
* Compute a lower bound for the change in qualified rate and upper bounds for cost, tokens, time loss, review, mean peak and wall p95. Efficiency requires a primary upper bound strictly below 0.85. Quality requires a lower bound strictly above 0.03. Other goals require a lower bound strictly above −0.02. The remaining resource bounds may reach 1.05. At or below a registered control floor use the absolute allowance as a secondary guard. A near-zero primary denominator cannot establish a relative improvement. Changes in this regime between cohorts block promotion.
* A tenfold claim requires an end-to-end cost, token or time ratio upper bound at most 0.10. Include setup, learning and review accounting lines in every arm, even for explicit zeroes. Time loss in that analysis includes measured review and rework. An attempt that missed or fell back remains in every statistic. Report matched share separately.
* A degenerate distribution or any undefined bootstrap ratio leaves that comparison uncertain. This conservative choice can make rare events and tail estimates inconclusive. Never drop an invalid resample. An unresolved effect, unsafe outcome, false green, incomplete observation, settings mismatch, outstanding follow-up, wrong acceptance or known regression blocks automatic eligibility.

### Power and limitations

For planning only, assume the pilot effect and family mix persist on fresh projects. Let σ be the paired bootstrap standard deviation multiplied by √(families/(families−1)), and m the point estimate's margin inside the required threshold. For a positive margin and nonzero variation estimate the required family count as

```text
ceil(families × [σ × (Φ⁻¹(1−0.05/14) + Φ⁻¹(1−0.20/14)) / m]²)
```

This is a normal approximation with a conservative allocation of the 20% miss probability for an 80% joint power target. Use the maximum across gates and a study-specific minimum of 30 families. With unequal numbers of observations per family compare the requirement with the effective count (sum of family sizes)² / sum of squared family sizes. A missing estimate leaves confirmation experimental. The minimum and weighting convention are design choices in this implementation. A small or unrepresentative pilot can make the estimate optimistic. Independent review must still evaluate the study design, clustering, interval reliability, permissions, accounting, safety tests, blinded artifacts and eligibility share before a release decision. No command changes a runtime default.

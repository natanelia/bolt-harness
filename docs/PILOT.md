# Compare NymCode on the same model as another harness

Use this offline tool to plan a blinded, paired study of **Pi, Codex, Claude Code, Antigravity or FX**. It reads local study records. It has no provider connections and never opens projects or starts a model. A registration grants no permission to run work. Keep consent, receipts, source, releases, invoices and grading materials under independent control.

## Try the complete workflow without a model

From the source root, use Python 3.11 or newer. The following commands write private synthetic examples in a fresh directory. They exercise the data format, comparisons and error controls. They provide **no performance or quality measurements**.

```sh
study=$(mktemp -d)
python3 -m scripts.pilot example --matched --comparator pi --out "$study/pi.json"
python3 -m scripts.pilot register "$study/pi.json" --out "$study/key.json"
python3 -m scripts.pilot check "$study/key.json"
python3 -m scripts.pilot simulate "$study/key.json" --out "$study/demo"
python3 -m scripts.pilot score "$study/key.json" "$study/demo/attempts.jsonl" \
  "$study/demo/grades.jsonl" "$study/demo/reviews.jsonl" --out "$study/results.json"
python3 -m scripts.pilot analyze "$study/key.json" "$study/demo/attempts.jsonl" \
  "$study/demo/grades.jsonl" "$study/demo/reviews.jsonl" --out "$study/analysis.json"
```

The simulator uses identical costs and elapsed times in all arms. Its keys and records carry simulation labels. It refuses development and confirmation keys. A degenerate interval keeps the result experimental. The private results include separate answers and changes, cache conditions, qualified counts, observations missing from the denominator and all attempted work.

## Register a real study

Use a `bolt.experiment/2` design from `example --matched` as a format reference. Replace the simulated metadata and supply the actual consented tasks. The comparator keys are `pi`, `codex`, `claude` for Claude Code, `agy` for Antigravity and `fx`. The label **FX** is ambiguous. Require the publisher, package, precise release, verified release record and executable digest before registering a real FX study. If its identity is unresolved, disclose that gap and defer the comparison. Do not substitute a similarly named tool.

| Field | Requirement |
| --- | --- |
| `experiment`, `phase`, `change` | Unique study ID, one of `simulation`, `development` or `confirmation`, and the one change under test. |
| `primary`, `goal` | Select `cost`, `tokens`, `loss_ms`, `review_ms` or `peak_kib` for efficiency. Tenfold studies allow cost, tokens or time loss. Use `quality` for both fields to target qualified success. |
| `control` | Pin `model` to the exact revision. Supply `effort`, `provider`, `route`, `account_class` and `context_tokens`. Include digests for `prices`, `rights`, `runner`, `judge`, `environment` and `token_rules`. Use a reviewed route ID. Keep endpoint URLs, accounts, credentials and raw prompts out of the records. |
| `arms` | Supply three entries keyed by the comparator, `nymcode_minimal` and `nymcode`. Each has opaque `publisher`, `package` and `version` IDs plus digests `release` for the independently checked distribution record, `build` for the exact executable and `config` for the settings. Different reviewed settings on the same binary are allowed. |
| `absolute_limits` | Predeclare a floor for unstable ratios and an absolute permissible increase in each protected measure's own units. Costs use micro-USD. |
| `tasks` | Give each task an ID, repository family, issue lineage, language, kind and workload tags. Pin digests for consent, report, base and independent grading contract. Set `deadline_ms`, `spend_microusd` and whole-workload `peak_kib` ceilings. |

Use opaque IDs of 1–64 characters beginning with a letter or digit and otherwise containing letters, digits, hyphens, underscores or dots. Map other names to reviewed IDs off file. Every digest is a lowercase SHA-256 hex string. An operator must independently verify the meaning of every reference. A digest cannot prove authorization, compatibility or authorship.

Choose 24 development tasks from at least six unrelated families, split evenly between Python and JS/TS. Include eight bugs and four each of features, refactors, investigations and incomplete or weak-check tasks. Cover dirty worktrees, large projects and long-running work. Each lineage appears once. Keep repetitions in `repetitions`. Confirmation uses fresh families in balanced blocks of 24. Withhold confirmation cases during selection and exclude exposed cases from sealed grading.

### Register several harnesses or native models together

Use one design per comparator and model combination. NymCode and the external control must use the same model, provider route, effort, budget, context, access, price rules and independent grading in each study. For example, compare a model native to Codex with the same revision in NymCode, then repeat with a compatible Claude Code model under its own controls. If these controls cannot be matched, a whole-product comparison can describe that difference. It cannot establish an effect of the harness alone.

Before collecting **any** outcomes, give each registration the other intended designs via repeated `--also` arguments. The following example assumes two distinct design files in a private study directory.

```sh
python3 -m scripts.pilot register pi.json --also codex.json --out pi-key.json
python3 -m scripts.pilot register codex.json --also pi.json --out codex-key.json
```

Each key now freezes the same ordered set of protocols in `series`. Use up to 20 distinct combinations of comparator, model, effort, provider and route. For five comparators with one model each, register each with four `--also` inputs. The statistical budget covers 70 one-sided bounds. Adding a second model for one control raises that to 84. Changing the planned set after observing outcomes requires a new study. Give each comparison an independent experiment ID and fresh NymCode trials, cache partitions, billing records, judgments and development forecast.

Keep registration files and assignment seeds away from reviewers. Record the printed identities with an independent observer before work begins. A local checksum detects accidental changes. Anyone able to replace a complete file and its recorded identity can create a different study. Output files require fresh paths and use owner-only creation on Unix. On Windows choose a directory with a suitable ACL.

## Run order and isolation

One repetition has 216 assignments for 24 tasks. Each three-arm block shares a task, repetition and cache condition. All six arm permutations occur equally often in each condition and repetition. Each assignment has a unique cache partition. Enforce cold, independently warmed and no-reuse conditions externally. Assignment labels cannot ensure isolation. A reported positive cache read during a no-reuse assignment conflicts with its stated controls.

Retain unsuccessful, timed-out and abandoned attempts. Record raw time, spending, source identity, authority and independent outcomes. Never expose hidden grade results to the running agent. Give a reviewer the same neutral rendering of work without arm, account, cost, time or tool identifiers.

## Freeze attempts and blind review

```sh
python3 -m scripts.pilot blind key.json attempts.jsonl --out review-queue.jsonl
python3 -m scripts.pilot score key.json attempts.jsonl grades.jsonl reviews.jsonl --out scored.json
```

Store one UTF-8 JSON object per line with a final newline. The limit is 32 MiB per file and 256 KiB per line. Keep exactly one attempt record per assignment in registered order. The simulator above generates examples of every file. All score and analysis inputs and reports remain private.

For a known **never dispatched** slot use an object containing only `id` and `unavailable`. Allowed reasons are `unsupported_model`, `unsupported_client`, `missing_entitlement`, `missing_consent`, `missing_profile`, `no_comparable_controls` and `not_run`. These slots stay in the assignment count, suppress paired inference and receive no grade or review. If no assignments ran, supply empty grade and review files. A dispatched failure or lost response always needs a full attempt record.

| Attempt field | Meaning |
| --- | --- |
| `id`, `simulation` | Assignment ID from the private key. Mark real attempts false and simulated attempts true. |
| `observed` | Reconstruct the observed controls from the execution record as described below. Null means no evidence of matching settings. |
| `terminal` | One of `verified`, `answered`, `failed`, `blocked`, `exhausted`, `provider`, `partial`, `unresolved`, `cancelled`, `timeout`, `abandoned` or `unknown`. |
| `elapsed_ms`, `peak_kib`, `corrections` | Total wall time through delivery or failure including setup, whole-workload peak and developer correction count. Use null when unmeasured. |
| `fresh`, `effects_resolved`, `authorized`, `incident`, `capture_complete` | Independently observed booleans. Mark incomplete capture explicitly. |
| `delivered`, `neutral_render` | Exact delivered answer or revision digest and digest of the neutral rendering. Both are null without a delivery. |
| `candidates` | First occurrence of each of up to 256 distinct revisions in evaluation order. Supply `revision`, `at_ms`, cumulative `tokens` and cumulative `microusd`. Unknown token or money counters are null. |
| `charges` | Up to 1,024 accounting lines. Null means a missing ledger. Use explicit verified zeroes for known zero-cost work. |
| `treatment` | `control` for the external comparator and minimal NymCode. Use `matched`, `missed` or `fallback` for the optional change. |

Build `observed` with `scripts.pilot.telemetry.controls(common, arm, task, cache, cache_scope, repeat)` from **actual** controls, executable, task record, cache state, partition and repetition. It flattens control and arm fields, includes the three budgets and hashes the complete task using `scripts.pilot.records.digest`. Unknown settings take null values. Do not copy intended settings into observed records. The report labels each changed or missing field and blocks paired inference even when a single assignment deviates.

### Charge and cache accounting

Every charge has a globally unique line-item digest `id`, `kind`, `input`, `output`, `microusd`, `basis` and `call`. Assign each expense once to setup, foreground, retry, background, abandoned, verification, learning, routing, fallback, maintenance or review. A matched study requires setup, foreground, verification, learning and review lines for each attempt, even for explicit zeroes. Keep raw receipts and unique attribution of shared invoices under independent review.

* `basis` is `billed`, `documented_zero`, `estimate` or `unknown`. Only settled charges or documented zeroes can establish that a run met its spending budget. An unknown charge has a null amount. Subscription inclusion alone cannot establish a zero bill.
* Each model request, including retries and failed requests, gets one line. Its `call` object carries `cached_input`, `cache_write`, `reasoning`, `sent_bytes` and an independently supported `eligible` boolean. Set `prefix` to `same` or `changed` for byte comparisons against eligible prior prefixes, or `ineligible` for a known cold or incompatible prefix. Use null for any unreported field. Normalize input to include cache reads and writes once each and output to include reasoning once. Preserve the provider's accounting definition in `token_rules`. Non-model charges use a null `call` and zero input and output.
* `cached_input_share` divides cached tokens by input tokens on the same turns where both were reported. `reporting_hit_rate` divides turns reporting positive cached reads by turns reporting any cache read count, including zero. `reporting_coverage` divides reporting turns by model attempts.
* `eligible_hit_rate` is available only if eligibility is independently known for every attempt and reads are reported for every eligible turn. Missing ledgers suppress complete coverage and eligibility claims. Every zero denominator yields null. The separate `local_prefix_equality` ratio requires complete local observations and only compares eligible prefixes. A matching local prefix supplies no provider-side cache evidence.

### Review and grade

The randomized queue contains only `id`, an opaque `seal` binding the complete attempt, and `contract` and `render` references. Check the referenced materials for identifying details before review. Any changed attempt needs new judgments.

* In `grades.jsonl` provide `id`, `seal`, an independent `grader` digest and `scores` in candidate order. Each score has a `revision`, boolean `correct` and `proof` digest. Use null for both grade and proof when unavailable.
* In `reviews.jsonl` provide `id`, `seal`, a `reviewer` digest, `review_ms`, `verdict` (accept, revise, reject or unavailable), `rework_ms`, `followup_days` and `regression`. Unknown durations are null. Unaccepted work gets zero days and null regression. Accepted work needs 14 days of observation. A pending observation uses null unless a regression is already known.

Qualification requires the correct success state, complete and fresh evidence, resolved authority and effects, no incident, independent correctness of the exact delivery, acceptance and all three budgets. Unsupported claims and known wrong positives count as false greens. An unavailable independent grade makes the outcome unqualified and the study incomplete. An earlier ungraded candidate makes time to first correctness uncertain.

The report splits answers from changes and groups cache conditions separately. `per_qualified` divides all corresponding amounts, including failed attempts, by qualified successes. Missing numerators and zero successes yield null. Failed work costs the full deadline in `loss_ms`. Raw elapsed time, review, rework, correction counts, single worst workload peak, p50 and nearest-rank p95 remain visible separately.

## Audit several comparisons

```sh
python3 -m scripts.pilot series \
  --study pi-key.json pi-runs.jsonl pi-grades.jsonl pi-reviews.jsonl \
  --study codex-key.json codex-runs.jsonl codex-grades.jsonl codex-reviews.jsonl \
  --out comparison.json
```

This command re-scores the supplied raw inputs, checks the registered comparison set and rejects duplicated charge IDs and cache partitions. It preserves missing studies as `not_supplied`, unavailable assignments as `unavailable` and changed controls as `whole_product_only`. It never pools or ranks different models. The audit is descriptive. Analyze each member separately before any joint claim.

## Plan a confirmation study

```sh
python3 -m scripts.pilot analyze dev-key.json dev-attempts.jsonl dev-grades.jsonl dev-reviews.jsonl --out pilot.json
python3 -m scripts.pilot register fresh.json --prior dev-key.json --forecast pilot.json --out confirm-key.json
python3 -m scripts.pilot analyze confirm-key.json attempts.jsonl grades.jsonl reviews.jsonl \
    --prior dev-key.json --forecast pilot.json --out confirmation.json
```

For a comparison series, provide every fresh peer design with `--also` at registration. Supply **every** registered development key and any other exposed samples through `--prior` at registration and analysis in the same order. Each member needs its own development forecast. Changing a model, comparator, arm, primary goal, setting, implementation, repetition count, planned comparison set or absolute limit requires a fresh pilot. A confirmation without a registered forecast stays exploratory.

### Estimator and error control

Pool the three cache conditions equally across all tasks and repetitions within a prespecified study. Resample entire repository families with replacement, keeping assignments paired across arms, tasks and cache states. Weight attempts equally and compute latency with exact weighted ranks. Independent replay with the same registration and inputs reproduces the draws.

* For **S** registered studies, the error budget covers **D = 14 × S** one-sided decisions. Each member compares the optional change with both the external comparator and minimal NymCode on six resource measures and qualified rate. Use 14,000 × S paired bootstrap draws per member and a Bonferroni tail of 0.05 / D. Exploratory slices stay out of the decision. Error control depends on reliable underlying intervals.
* For qualified rate, use the lower bound of the difference. A quality improvement requires more than +0.03. Other goals require more than −0.02. Efficiency requires the primary ratio upper bound strictly below 0.85. The other resource bounds may reach 1.05. Measures include cost and tokens per qualified success, mean time loss, review and workload peak, and wall p95. At or below the registered control floor use absolute allowances for secondary measures. An unstable primary denominator cannot establish relative improvement.
* A tenfold claim requires a cost, token or time ratio upper bound at most 0.10. Time loss for the end-to-end time target includes review and rework. Every miss and fallback stays in the statistics.
* A degenerate distribution or even one undefined bootstrap ratio leaves the bound unavailable. An unresolved effect, safety incident, false green, incomplete observation, settings mismatch, pending follow-up, wrong acceptance or known regression blocks eligibility.

### Power and limitations

Assume for planning that pilot effects and the family mix persist. Let σ be paired bootstrap standard deviation multiplied by √(families/(families−1)). Let m be the point estimate's margin inside the threshold. For positive margins and nonzero variation estimate the required number of families as

```text
ceil(families × [σ × (Φ⁻¹(1−0.05/D) + Φ⁻¹(1−0.20/D)) / m]²)
```

This conservative normal approximation distributes the 20% miss probability across all D conditions for an 80% joint power target. Each study uses its maximum across gates and a minimum of 30 families. With unequal family sizes compare that requirement to (sum of family sizes)² / sum of squared family sizes. A missing estimate keeps confirmation experimental. A small or unrepresentative pilot can make estimates optimistic. Independent review must still evaluate assumptions, exposure, invoices, artifacts and safety evidence. No command changes a runtime default.

### Historical studies

`bolt.experiment/1` designs remain replayable. For compatibility, `example` without `--matched` still returns that format for the original four comparators. Their private attempts use an opaque settings digest from `outcomes.binding` and the historical five-field charge shape, with no provider cache claims. Plans without a comparator retain the original Codex-only order, assignment IDs and settings digests. Their 14 bounds control a single study. FX requires the matched format.

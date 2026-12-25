# Opt-in local suggestions

The first proposal type records a reviewed import redirect. This can help a developer identify a repeated operation and test whether it eliminates work. No model or guest is called by `learn`. Suggestions are never injected into prompts, executed automatically or promoted to a default.

1. Use the [recipe preview](RECIPES.md), inspect the patch and run it through the independent checker.
2. Record your own decision with `bh review TASK --record accept --revision FULL_ID --review-ms N`. Chat can also record `/accept TASK` after a fresh confirmation. The comparison labels that duration as time at the confirmation prompt. A rejection or revision request cannot seed a proposal.
3. If the operation merits study, record a short owner label, an experiment ID and the time you spent. Labels accept 1–48 letters, digits, underscores or hyphens. A valid example follows.

```sh
bh learn propose TASK --owner dev --experiment imports-1 \
  --discovery-ms 90000 --preview-ms 8500 --days 3
bh learn show TASK
bh learn compare TASK --control CONTROL_TASK
bh learn revert TASK
```

The suggestion ID is its originating task ID. `/suggest TASK` and `/forget TASK` show and revoke suggestions from chat. Plain `/forget` clears only the in-memory prompt history. Reverting preserves the patch and human judgment. A durable revocation prevents recreating the suggestion from that task. GC removes validated derived files with their origin. The maximum lifetime is seven days, also capped by the original evidence window. Managed environments must grant `learn` for proposals, lookups and comparisons. Changes require the Unix private-state lease.

## Interpreting the comparison

Compare against an independent, reviewed edit or external patch that achieved the same result. Both receipts must be standalone, verified, fresh and accepted. Bolt compares the exact scope and input identities, output bytes, checker, frozen contract, limits and policy. A change to the selected checkout invalidates the comparison. The suggestion stores a digest of this scope. A new operation still requires its own preview, source authorization and verification.

The command displays the two recorded intervals and model decision counts. The reported preview time is included on the recipe side. Review time is displayed separately. The idealized break-even count divides one-time discovery time by the observed positive difference and rounds up. An unknown provider bill stays unknown. Preparation outside the control run is unobserved.

One previously accepted pair is selected evidence. It excludes misses, ongoing maintenance, independent holdouts, follow-up and unobserved failures. A positive difference cannot establish a speedup or quality preservation. Keep using the simpler explicit operation when it performs equally well. Fresh paired trials, consented tasks and the PRD decision thresholds still apply.

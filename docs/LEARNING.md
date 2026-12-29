# How NymCode adapts

## Model guidance

Auto starts with short instructions. The model's name, price and size never authorize more tools. After an invalid action, edit conflict, duplicate read, unchanged check or repeated failure, an already needed request can carry one targeted hint per failure class. A single relevant file or current span can supply one response example in the changing tail. For a current editable span in ordinary Trusted chat, NymCode shows how to cite it or make an explicitly requested change. After a downgrade the example can only suggest a read or an answer. No new provider request is created. Identical instructions and tool definitions remain reusable. An unconsumed offer is distinct from a sent request.

After a successful recovery, ordinary chat can try a single example on the next task of the same family within 30 minutes and then withhold it. This is a session experiment. Use `/why` for the trigger and bytes, `/learning off` to disable reuse across tasks, and `/help-level minimal` to suppress optional guidance. `/help-level guided` selects the longer reference and examples. Required safety messages, schema validation and grants stay in force. In this preview the automatic response examples apply to direct ChatGPT and local project work. Live commands, add-ons and the legacy attached client stay outside that adaptation.

## Starting from a name

In guided project chat, one code identifier can supply an exact first observation. A short line resembling an assignment or declaration must contain its only occurrence in the approved project. Try “How long is retryDelay?” or put one name in backticks. An explicitly attached file, an existing conversation, multiple matches, a project add-on or Full access rules out this optional step. NymCode reports the lookup time, bytes and misses under `/why`. A mention can be misleading. The model still decides how to use it, and every edit follows the usual authority checks.

Auto leaves the first request alone. When a model submits an invalid request or repeats an unproductive search without collecting a usable span, NymCode can try this lookup once before its next decision. It takes the name from the developer’s original message. The same restrictions apply, and an edit, a prior coaching example, a learning trial or an exhausted decision allowance rules it out. A hit appears beside the failure in the next request. A miss adds local work only. Neither grants a new attempt or extends a limit. Use `/why` to see **Recovery lookup**, or `/help-level minimal` or `/learning off` to disable it.

The local GGUF peer also has [optional output guidance](../integrations/local/README.md#limit-decoding-to-useful-actions) for testing constrained choices without changing a reusable prompt. It does not alter the project permission or grant access to a tool.

## A fresh lookup for an identical question

During ordinary **Read only** chat with automatic help, NymCode can remember how to start one recurring investigation. Ask about a definition. If the model read one to three small ranges, cited every one and reported token counts, NymCode can reopen those exact ranges together before its next answer. The model must still answer from current evidence. There are no background model calls.

For example, ask “Where is `shipping_fee` defined?” If the agent searches all approved project files for exactly `shipping_fee` and cites its only match, the next identical question can begin with that search. NymCode reads the identifier from your current question. The routine stores a digest and citation coordinates. It cannot construct a query from model output. Each repeat searches the full selection, so adding a file can invalidate the observation before the next request. Use one backticked ASCII identifier of up to 64 characters. A scoped search, two names, a different query or a nonunique result stays on the ordinary path.

* **Controls** — `/learning` shows the latest decision, `/learning off` clears and disables the routine for this chat, `/learning auto` enables it again, and `/learning reset` drops its observations. `/why` on a trial shows the bytes and time of the fresh read. `/forget` clears the conversation memory as well.
* **Scope** — A candidate is limited to one ordinary, self-contained, read-only question, up to three disjoint cited spans of at most 100 lines each and 4 KiB total, the same checkout revision, route, grant and tool schema. A named search has exactly one match and one cited line. The controller repeats the approved inspection through its usual checks. The session retains the selector and digests. No raw excerpt becomes a skill. A contextual follow-up, a new grant, explicit scope or live command cannot borrow that selector.
* **Evaluation** — After three successful shortcuts NymCode withholds the shortcut once for a control. It stops using the routine if the answer or citations change, the request is interrupted, or the trial fails to reduce decisions, total reported tokens and projected prompt bytes. NymCode requires input, output and cached-input counts for every decision in both the control and the trial. A missing cache count is unknown. It cannot train a routine, and loss of coverage or a rise in uncached input plus output retires an existing routine. An overlapping read, an uncited range or a search without a unique cited match cannot train it. The skill expires after 12 subsequent tasks or 30 minutes. A source change, permission change, negative review or switch of help level invalidates it. No automatic installation or persistent promotion occurs.
* **Limits** — Matching a previous answer cannot prove that it was correct. Decision and token reductions compare successful trials with the last control or initial observation. Retired trials receive no credit. These are observations in this chat. They say nothing about billed savings or quality on other tasks. The terminal [regression suite](../scripts/check_conversation.py) uses synthetic provider reports to exercise invalidation by source change, challenge, missing counters, regression, removal and reauthorization. The named-search fixture observes 2, 1, 1, 1, 2 and 1 model calls in six consecutive questions. The fifth question is the control.

## Opt-in local suggestions

The first proposal type records a reviewed import redirect. This can help a developer identify a repeated operation and test whether it eliminates work. No model or guest is called by `learn`. Suggestions are never injected into prompts, executed automatically or promoted to a default.

1. Use the [recipe preview](RECIPES.md), inspect the patch and run it through the independent checker.
2. Record your own decision with `nymcode review TASK --record accept --revision FULL_ID --review-ms N`. Chat can also record `/accept TASK` after a fresh confirmation. The comparison labels that duration as time at the confirmation prompt. A rejection or revision request cannot seed a proposal.
3. If the operation merits study, record a short owner label, an experiment ID and the time you spent. Labels accept 1–48 letters, digits, underscores or hyphens. A valid example follows.

```sh
nymcode learn propose TASK --owner dev --experiment imports-1 \
  --discovery-ms 90000 --preview-ms 8500 --days 3
nymcode learn show TASK
nymcode learn compare TASK --control CONTROL_TASK
nymcode learn revert TASK
```

The suggestion ID is its originating task ID. `/suggest TASK` and `/forget TASK` show and revoke suggestions from chat. Plain `/forget` clears the in-memory conversation, optional session routine and future local prefix reuse. Task receipts stay available. Reverting preserves the patch and human judgment. A durable revocation prevents recreating the suggestion from that task. GC removes validated derived files with their origin. The maximum lifetime is seven days, also capped by the original evidence window. Managed environments must grant `learn` for proposals, lookups and comparisons. Changes require the Unix private-state lease.

## Interpreting the comparison

Compare against an independent, reviewed edit or external patch that achieved the same result. Both receipts must be standalone, verified, fresh and accepted. NymCode compares the exact scope and input identities, output bytes, checker, frozen contract, limits and policy. A change to the selected checkout invalidates the comparison. The suggestion stores a digest of this scope. A new operation still requires its own preview, source authorization and verification.

The command displays the two recorded intervals and model decision counts. The reported preview time is included on the recipe side. Review time is displayed separately. The idealized break-even count divides one-time discovery time by the observed positive difference and rounds up. An unknown provider bill stays unknown. Preparation outside the control run is unobserved.

One previously accepted pair is selected evidence. It excludes misses, ongoing maintenance, independent holdouts, follow-up and unobserved failures. A positive difference cannot establish a speedup or quality preservation. Keep using the simpler explicit operation when it performs equally well. Fresh paired trials, consented tasks and the PRD decision thresholds still apply.

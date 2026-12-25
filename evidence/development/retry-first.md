# Which test should run after an edit?

`--retry-first` moves the previously failing regression to the front for **one edit**. It also enables `--fail-fast`. Both modes can stop after a complete file exposes a confirmed failure. The baseline and accepted revision still need all three files. The control below is `--fail-fast` in the original order.

## The comparison

A Python function and a JavaScript function each have three test files. Remove lane B. Test 1 requires deleting AB. Test 2 requires deleting BA. Test 3 checks that unrelated AC survives. The initial function leaves AB in place. The first private edit clears all links, failing test 3.

- **Repeat** drops links touching A too. Test 3 still fails. Trying it first saves two guest starts. The next edit passes, after running all files in the order 3, 1, 2.
- **Change** returns the input unchanged. Starting with test 3 now adds a launch before test 1 fails. Both schedules run the complete group for the final correct edit.

The rows compare identical scripted decisions in separate session journals. Each pair agrees on the base, frozen contract, three candidate identities and final grade. Each observed file starts a fresh Linux VM. The task launcher retains its outer container within one repair. The group launcher retains it for one test group.

| Fixture and raw results | Launcher | Starts | Total seconds | Seconds checking rejected edits |
| --- | --- | ---: | ---: | ---: |
| [Python, repeat](retry-first/python-repeat-task.jsonl) | Task | 12 → 10 | 103.030 → 84.507 | 50.744 → 29.949 |
| [JavaScript, repeat](retry-first/javascript-repeat-group.jsonl) | Group | 12 → 10 | 171.536 → 147.218 | 88.042 → 63.827 |
| [Python, change](retry-first/python-change-group.jsonl) | Group | 10 → 11 | 68.468 → 79.694 | 28.865 → 34.897 |
| [JavaScript, change](retry-first/javascript-change-task.jsonl) | Task | 10 → 11 | 121.929 → 149.721 | 48.797 → 62.299 |

Together the four repairs used 44 → 42 guest starts and 464.96 → 461.14 seconds. The 3.82-second difference is small relative to observed variation. For instance, the final, successful JavaScript check in the change case took 33.8 seconds in one arm and 44.6 seconds in the other. Both launched the same three files in the same order.

The times include the repair process from start to exit. Check costs cover host spans for the two rejected revisions on the measured dependency path. They are part of the total. Setup times and all unsuccessful attempts remain in the repair time. Separate audit commands and the six-start independent recheck of the second edit are outside the repair comparison. No model requests, engineer review periods or account charges were simulated.

One pair per cell on shared Linux x86-64 hardware, with warm images. The order alternates within each language and scenario. Missing independent trials, real model behavior, human review and a measured frequency of repeat failures preclude a general estimate. The intervention remains off by default. In particular, there is no reason to use it if one primary check usually catches the next failure.

## Evidence and replay

The repairs used a static musl checkpoint build at `bac88c6`. Version 1 of the capture contains the JSON event history, the recovery journal projection, explanation and selected revision IDs. The timing subtotal is reconstructed from the actual span IDs and host times. The [audit](../../scripts/check_retry_first.py) replays these files offline.

```sh
python3 -EsB scripts/check_retry_first.py --audit evidence/development/retry-first/*.jsonl
```

Fresh collection requires the pinned [guest and launcher](../../docs/RUNNER.md). Supply the release binary and a new output file. The session client supplies one inspection and up to three edits. No provider credentials are needed.

```sh
python3 -EsB scripts/check_retry_first.py --binary "$BH" --out results.jsonl \
  --language python --case repeat --launcher task --first retry --edits 3
```

## A stopped repair

Version 2 also stops each repair after its **second** wrong edit. This gives a reviewer a failed candidate to inspect. The controller at `bf24b63` identifies files in their original contract order, records actual execution order separately and attributes host check time to each private revision. Each trial also sends the retained second edit through all three baseline and all three candidate files using `bh check --candidate`. Use `--edits 2 --launcher file` for these runs. Both the shortened and full check must report a failure.

The [first JavaScript attempt](retry-first/javascript-incomplete.txt) ended at exit 5 with incomplete or invalid observations. Its [initial settings](retry-first/javascript-incomplete.json) survived. This version of the collector discarded the temporary receipt when it stopped, so the failed stage, start count and elapsed span are unknown. A native library build and model checking were running concurrently. This does not establish the cause. The collector now saves an unexpected terminal result before stopping, and the audit rejects the incomplete sample. No completion, pass or speed estimate is assigned to it.

| Second candidate | Fail fast | Retry first | First failed file in retry order | Independent check |
| --- | ---: | ---: | --- | --- |
| [Python, repeat](retry-first/python-repeat-file.jsonl) | 9 starts | 7 starts | 3, checked first | File 3 failed |
| [JavaScript, change](retry-first/javascript-change-file.jsonl) | 7 starts | 8 starts | 1, checked second | File 1 failed |

The Python runs shared the host with compilation. The separate JavaScript trial ran after compilation and formal checking ended. These two pairs test rejection and attribution only. Neither supplies a speed estimate. The independent checks launched all six guests each time and rejected the same candidate. The audit verifies the original file numbers in both `bh revisions` and the JSON history, replays the rejection, checks the child binding and verifies the `bh explain` per-attempt time totals.

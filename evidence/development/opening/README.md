# Can a model use the first useful observation?

This offline development experiment begins with a normal message in project chat. Each project has three synthetic files, an exact answer, one permitted correction and unrelated values that must survive. Reuse the four exposed projects in the [transfer pilot](../local-transfer/README.md) and add two cases involving a locale and a retry count. These six small projects do not represent a distribution of real repositories.

**Count a delivery only after reading it back.** Questions require the exact unquoted value and a matching current citation. Changes require the exact patch, preserved adjacent values, a confirmed save in the temporary project and consistent evidence. The project has no registered behavior test, so even a correct saved edit is partial. A private candidate does not count as a save.

## Controls

Two pinned binaries use the same projects, budgets and CPU-only peer. The opening protocol uses Bolt `aba1158` on CPUs 0 and 1. The finish protocol uses `2982e84` on CPUs 2 and 3. Both are checkpoint development builds for Linux x86-64 with release optimization, LTO off and 16 codegen units. The latter binary can accept an explicit completion summary attached to one exact edit when the task contract permits it. The compiler also includes intervening changes, including ChatGPT accounting. These are separate development observations. They do not isolate the cost of a single change.

Both [opening](opening-scripted.jsonl) and [finish](finish-scripted.jsonl) scripted controls correctly deliver six answers and six edits in 18 decisions. Both deliberately use two decisions per edit to test the ordinary fallback. The first prompt changes when the optional completion example is offered. Use equal initial bytes only when comparing decoding options on the same binary.

```sh
d=evidence/development/opening
python3 -IB scripts/bench_opening.py --audit "$d/opening-scripted.jsonl"
python3 -IB scripts/bench_finish.py --audit "$d/finish-scripted.jsonl"
python3 -IB scripts/test_bench_opening.py
```

Capture requires a private machine with enough headroom for the pinned [local model](../local/README.md), the matching interpreter and the exact development binary. Logs contain identities, counts, grades, timings and action labels. They omit model replies and private connection details. Replay uses Python only and rejects changed controls, substituted patches and missing rows. The local digest detects corruption. It cannot prove authorship.

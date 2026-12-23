# One missing TypeScript result

The controller for the second command in pair 11 of the TypeScript trial stopped during a workspace disconnect. The measured series uses alpha.3 as control and the performance preview as candidate. The preview completed its part of pair 11. The control has **no result**. The full 180-second deadline enters its time-loss total. No wall time, candidate verdict or peak is inferred for this control task.

1. The [original prefix](prefix.jsonl) ends after the completed half of pair 11. It includes the header, two warm-ups, ten complete pairs and one preview result.
2. The [two-frame journal](journal.b64) contains a task start and a guest intent. [Reading the task](explain.jsonl) returned exit 6 because the intent remained unresolved.
3. The local daemon [recorded](guest.jsonl) creation, attachment, execution, exit and destruction of the guest carrier for that specific effect. Its zero exit code cannot establish the result of the missing operation. No guest from that operation was left running.
4. [The continuation driver](../../../scripts/finish_trial.py) checked the original inputs, binaries, recording, process identity and schedule. It preserved the prefix, inserted the missing attempt with null duration and continued with pair 12 of the original schedule. It did not resume or retry the task that lost its receipt.
5. [The offline audit](../../../scripts/check_performance.py) binds this exception to its original evidence and verifies the schedule and deadline charge. The rule applies only to [this recorded series](../typescript.jsonl). A new measurement starts its own series with `scripts/compare.py`.

The result is unknown even though the local guest is gone. The interrupted task provides no evidence for either build's correctness or a comparative speed benefit.

# Cancelling a local model load

An interruption should leave the conversation usable. It must never turn partial model verification into a cache hit. At [the loader change](../../integrations/local/chat.py) in `0fcd6b3`, a second request after cancellation starts from byte zero, even if it names the same file. Only the connection checkpoint can identify a cancelled request. A model library returning EOF or a failed constructor cannot clear that failure.

[Activation](Activation.tla) covers two request opportunities. The first may be rejected, succeed, stop while reading, stop at the checksum, or fail during creation. A native object that has already been constructed must close cleanly before another request can use the worker. The second opportunity needs both a new message and new authentication. The model can also have changed between turns.

[TLC 1.8.0 and tla-ts 0.0.24](Activation.report.json) each generated **181 states**, reached **111 distinct states** at depth **13** and checked nine invariants plus termination. Fourteen single faults each produced a counterexample to the intended invariant at the same depth in both engines. These include reusing a grant, retrying without a message, continuing a partial digest, ignoring a failed close, installing after a stop and disabling recovery altogether.

This is a finite reasoning aid. Two abstract read blocks represent a complete stream. Equality, timestamp observations, native completion and session authentication are inputs. Weak fairness assumes each scheduled operation eventually returns. The model does not prove native cleanup, the hashing implementation, or a wall-time bound. The [loader tests](../../scripts/test_local_activation.py) exercise the actual descriptor and exact digest with a controlled constructor. [LocalStop](../LocalStop.tla) and [LocalReset](../LocalReset.tla) separately cover cancellation during inference.

## Check again

Use the [pinned offline checkers](../README.md), a Git checkout containing `0fcd6b3` and a local `TLA_JAR` pointing at the approved jar. The checker hashes the implementation from that commit as data. It does not run code from the archived tree.

```sh
python3 -ISB formal/activation/check_activation.py --tlc-jar "$TLA_JAR"
python3 -EsB -m unittest discover -s scripts -p test_local_activation.py
```

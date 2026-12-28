# Remove the stale connection and keep the original map

Given `AB, AC, BA`, removing lane B should leave only `AC`. The old implementation retained both `AB` and `AC`. A valid patch also leaves the caller’s original list unchanged. The [six frozen cases](../../../tests/fixtures/lanes/acceptance.json) distinguish those behaviors.

The Linux x86-64 build from `364f5ec` reached the same candidate through a scripted repair, an external patch and the [guest readiness probe](../offline/doctor-guest.json). All three used the same checker. The scripts sent no requests to a live model. Human acceptance remains unmeasured.

| Case | What Bolt observed | Guest launches |
| --- | --- | ---: |
| [Delete every connection](clear.jsonl) | Failed 4 of 6, including preservation of AC | 2 |
| [Mutate the old snapshot](mutate.jsonl) | Failed 4 of 6, even where the returned list was correct | 2 |
| [Repair after one wrong attempt](scripted.jsonl) | Verified 6 of 6 after the first candidate failed | 3 |
| [External diff](correct.jsonl) | Verified 6 of 6 on the identical candidate | 2 |
| [Stale base](stale.jsonl) | Stopped before guest work | 0 |

## Where time went

Durations below are seconds for one run on a shared machine. The rejected check, guest stages and longest span are parts of the elapsed time. The guest runs covered isolation and execution. These observations do not estimate throughput.

| Input | First eligible | Delivered | Guest stages | Rejected candidate | Longest interval |
| --- | ---: | ---: | ---: | ---: | --- |
| [Scripted repair](scripted.trace.jsonl) | 30.866 | 30.877 | 30.821 | 10.493 | candidate, 10.682 |
| [External patch](correct.trace.jsonl) | 20.036 | 20.040 | 20.010 | 0.000 | candidate, 10.556 |

The scripted path spent 22.458 seconds attaching guests across three attempts, 72.7% of elapsed time. The corresponding figure for the external patch was 14.587 seconds. Images were already available. A separate local model trial shared the machine. This run gives a reason to study guest startup before spending effort optimizing the diff renderer.

The independent probe took 12.687 s. Check the [traces](report.json) against the original inputs with the [offline reader](../../../scripts/audit_lanes.py). A separate [add-on test](../offline/agent-addons.json) checked that disabling grants prevented the first MCP dispatch.

## Repeat the checks

From a full source tree, replay the records without launching a guest.

```sh
python3 -EsB scripts/check_release11.py --witness evidence/alpha11 --require witness
```

For fresh observations set `BH` to the absolute executable path on a [configured Linux x86-64 host](../../../docs/RUNNER.md).

```sh
set -eu
RUN=$(mktemp -d)
python3 -EsB scripts/check_agent_addons.py "$BH" --out "$RUN/agent-addons.json"
python3 -EsB scripts/check_probe.py "$BH" --out "$RUN/doctor-guest.json"
python3 -EsB scripts/check_lanes.py "$BH" --out "$RUN/lanes"
python3 -EsB scripts/audit_lanes.py "$RUN/lanes" --binary "$BH"
```

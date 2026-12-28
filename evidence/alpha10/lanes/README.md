# Can Bolt distinguish a repair from a shortcut?

**Remove lane B.** Starting with AB, AC and BA, the old implementation returned AB and AC. The only valid answer is AC, with the original map still intact.

A scripted client first tried clearing every link. Bolt reported the lost AC. The second change removed both incoming and outgoing connections to B and kept the original list intact. Bolt independently checked the [same patch](../../../tests/fixtures/lanes/correct.patch) as an external diff. The [installed guest probe](../offline/doctor-guest.json) ran the bundled repair again. The three routes agreed on the base, final revision, patch, contract, failing example and six final outcomes.

| Trial | Result | Fresh guest launches |
| --- | --- | ---: |
| [Clear all links](clear.jsonl) | Failed 4 of 6 | 2 |
| [Return the right graph after changing the input](mutate.jsonl) | Failed 4 of 6 | 2 |
| [Scripted client with an unsuccessful attempt](scripted.jsonl) | Verified 6 of 6 | 3 |
| [External patch](correct.jsonl) | Verified 6 of 6 | 2 |
| [Patch changed after review](stale.jsonl) | Refused as stale | 0 |
| [Guest readiness example](../offline/doctor-guest.json) | Verified 6 of 6 and replayed | 2 |

The [scripted trace](scripted.trace.jsonl) took 10.730 s. The first eligible patch was available at 10.727 s, including 3.805 s spent checking a rejected edit. Guest stages took 10.709 s of the task. The [external check](correct.trace.jsonl) took 7.777 s, of which 7.765 s were guest stages. The separate installed-guest probe took 10.348 s. Each figure describes one Linux x86-64 run with a build sharing the machine. There was no inference or human review. The attached client’s usage is unknown to Bolt. These observations cannot estimate a live developer’s time to acceptance.

An independent [add-on control](../offline/agent-addons.json) asked about the checkout using a scripted local peer. With selected tools Bolt cited both relevant lines. When the grant was absent the request stopped before an MCP call.

## Reproduce on the frozen preview

The first command checks the records in the source tree without launching a client. It rebuilds expectations from the fixture and compares complete evidence, including the inputs after each call. The remaining commands require a trusted Linux binary in `BH`, the installed [checkpoint guest](../../../docs/RUNNER.md) and an unused private output directory in `RUN`.

```sh
python3 -EsB scripts/check_release10.py --witness evidence/alpha10 --require inputs witness
mkdir -m 700 "$RUN"
python3 -EsB scripts/check_agent_addons.py "$BH" --out "$RUN/agent-addons.json"
python3 -EsB scripts/check_probe.py "$BH" --out "$RUN/doctor-guest.json"
python3 -EsB scripts/check_lanes.py "$BH" --out "$RUN/lanes"
python3 -EsB scripts/audit_lanes.py "$RUN/lanes" --binary "$BH"
```

The commands above exercise the published examples. [Additional terminal tests](../../../formal/README.md) cover missed evidence and authority changes. Neither set establishes that arbitrary patches are safe.

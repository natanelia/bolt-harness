# Fewer choices when working across folders

The Linux alpha.10 terminal deliberately uses one stable wire schema across permissions. A small model can spend its turn choosing a host command while it only has permission to read a private copy. Rust rejects the command. This experiment checks whether hiding unavailable choices while sampling helps the model complete a task. It leaves the ordinary client, context, prompt bytes and cached wire identity alone.

[Mask](mask.py) examines a complete known Sandboxed request just before decoding. It can keep single-path reads, workspace and tool discovery and a closing answer. It narrows citations to inspected spans from the current private revision. Closing without evidence is possible so the model can stop. The checker can withhold the answer. An edit requires a current editable span, an opened matching file and remaining allowance. No host command is offered. A guest request still needs a private editing session and opened inputs. Only the Rust executor can authorize an operation.

The input must have the expected schema, policy, complete catalog and permission fields. The file text, names, instructions in tool output and wording of the goal never select operations. Unknown frames keep the standard decoder grammar. Neither grammar is an enforcement mechanism.

## Test

Use Linux x86-64, Bubblewrap, Python 3.11+, and the [same runtime and approved local model](../cross-folder/README.md) as the reference. Set `BH`, `PYTHON` and `GGUF` to absolute paths. Running the last two commands uses local CPU inference and then audits the observations. It needs no account or network.

```sh
lab=experiments/local/sandbox-actions
python3 -ISB -m unittest discover -s "$lab"
python3 -ISB "$lab/trial.py" --audit "$lab/scripted.jsonl"
work=$(mktemp -d)
taskset -c 2,3 "$PYTHON" -IB "$lab/trial.py" --binary "$BH" --gguf "$GGUF" \
  --scripted "$lab/scripted.jsonl" --capture "$work/native.jsonl"
python3 -ISB "$lab/trial.py" --audit "$work/native.jsonl" --scripted "$lab/scripted.jsonl"
```

The [synthetic test frames](frames.json) cover five states of the original cross-folder chat. In the [scripted control](scripted.jsonl), the three cases retained the matching cited value, exact 94-byte private diff, original files, three effective downgrades and one rejected near match. The local worker recorded the proposed grammar for each scripted action. There was no model. Any later CPU measurement must use an independent client and peer per task. The worker compares the actual message and selected grammar at each decode. The reference checker separately grades the response and saved evidence. A private edit remains unverified.

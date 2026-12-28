# Can the same prompt use fewer executable pages?

The [alpha.10 prompt measurement](../../../evidence/alpha10/interactive/README.md) showed 708 KiB higher median PSS than alpha.9. The [page probe](../preview-pages/README.md) attributed 684 KiB of that difference to executable pages. This Linux x86-64 experiment tests whether grouping code that actually runs before the editor is ready can recover that space. It leaves the release and every installed copy alone.

## Question and controls

Start with the Linux musl checkpoint build from `d893691`, SHA-256 `486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10`. The primary observation is PSS at the complete default `bh` editor. Also measure anonymous and file-backed PSS, the first file preview, first-prompt time and continuous launch through preview. Exercise explicit `bh chat` and `bh tui` as transfer cases. All paths must return the same terminal bytes, including the final cursor position, read scope, task limit, warning and exact contents of the selected source.

First use an instrumented run only to identify candidate linker inputs. Neither its timing nor its memory can represent a native terminal. A link with exact symbol names is a diagnostic. A usable layout should survive a fresh build and changes to function addresses or crate hashes. Avoid teaching a release linker specific addresses from a single task.

For each selected build use 100 balanced pairs per invocation after warm-up. Each arm has eight separate executable copies and runs in a fresh PTY. Only the prompt capture samples memory at the intermediate screen. The continuous trace must reach the first checked file preview without that pause. Compare medians, p95 values and paired observations. A 15% reduction in median prompt PSS is a reason to investigate. Check regressions above 5% on the other paths before recommending a change. The [PRD](../../../docs/PRD.md#11-release-criteria-and-build-order) requires further evidence to promote any default.

## Run on Linux

Set `CONTROL` and `TRIAL` to the two trusted executables. Use an existing private folder for `RUN`. Run the commands from the root of this repository.

```sh
lab=experiments/terminal/prompt-layout
python3 -ISB -m unittest discover -s "$lab"
python3 -ISB "$lab/pair.py" "$CONTROL" "$TRIAL" --cycles 100 --out "$RUN/prompt.jsonl"
python3 -ISB "$lab/pair.py" "$CONTROL" "$TRIAL" --cycles 100 --continuous --out "$RUN/wall.jsonl"
python3 -ISB "$lab/pair.py" --audit "$RUN/prompt.jsonl"
python3 -ISB "$lab/pair.py" --continuous --audit "$RUN/wall.jsonl"
```

The wrapper uses a private instance of the [original driver](../../../scripts/bench_welcome.py) and [alpha.10 screen definitions](../../../scripts/bench_welcome10.py). Each file names both binaries, the experiment, the launch driver and the terminal fixture. Replay checks those protocol identities, the control digest, warm-ups, ordered observations, expected transcript digests, measurements and closure. It can detect inconsistent recordings. It cannot certify authorship or semantic equivalence outside the measured path.

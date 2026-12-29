# Bolt Local on Linux x86-64

The unsigned [companion](audit.json) combines the [alpha.12 terminal](../../platforms/README.md) with launcher 0.3.0. Supply your own compatible model, Python and runtime dependencies. Two independent packages produced identical bytes. The archive is 4,573,917 bytes. Its SHA-256 is `374fc19ba8fa901f3e29dfe4161fa9b3523d2f371caae5d46270141dc38cbd49`.

| Exercise | Observed outcome |
| --- | --- |
| [Scripted reply](fixture.json) | After a forced exit the replacement controller answered the question with a citation. |
| [Qwen, no request](idle.json) | The profile was saved, reopened and closed without starting inference. |
| [Qwen, real request](infer.json) | The controller cancelled a partial model read. The next attempt read the complete model and returned a cited answer. The separate welcome exercise checked the answer value and stopped the interpreter. |

In the welcome exercise the saved prompt reopened in **4.50 ms**. The first answer took **77.64 seconds**. Combined PSS sampled during that request was **2,356.3 MiB**. This includes model inference. The [100 launch pairs](../../local/README.md) stopped at the prompt. These clocks answer different questions.

This was one CPU inference exercise on a shared Linux x86-64 machine using Qwen2.5-Coder-1.5B-Instruct Q4_K_M. It measures neither answer quality across tasks nor the speed of a remote provider.

## Repeat the check

From the root of a trusted checkout, [replay the records](../README.md#check-your-copy) or run the [installation exercise](../../../../scripts/check_local_bundle.py) with the same trusted launcher, CPU setup and weights.

```sh
taskset -c 0,1 "$PYTHON" -IB scripts/check_local_bundle.py \
  --distribution dist/alpha12 \
  --app dist/alpha12/apps/Bolt-5.0.0-alpha.12-preview-app-linux-x86_64.tar.gz \
  --sha256 49692589fba882d9257800291ebc4a146af3ca61f682a9ffbbd104948f2a02ef --launcher "$STARTER" \
  --archive dist/alpha12/local/Bolt-Local-0.3.0-alpha.12-linux-x86_64.tar.gz \
  --gguf "$MODEL" --infer
```

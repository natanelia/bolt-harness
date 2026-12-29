# Bolt 5.0.0-alpha.13

29 December 2026 · Unsigned preview · Controller `1585cc90347dada6602b51d2e6c4bed9602e09e0`

[Start a chat](../../README.md#start-a-chat) · [Connect Amazon Bedrock](../../docs/BEDROCK_START.md) · [Install on macOS](../../docs/MAC_INSTALLER.md) · [Build from source](../../docs/BUILD.md)

## Sign-in

Open Bolt and type `/login` to choose a provider. Use `/login bedrock` to go straight to AWS. The profile list, model selection and key entry run in the terminal. If a supported SSO profile needs a new session, Bolt offers browser sign-in through AWS CLI v2. The confirmation shows the AWS billing terms. Connecting does not invoke a model.

The Linux exercise used a temporary home, synthetic AWS files and no live account. The [Bedrock report](terminal/auth.json) records the release, fixture and driver identities for 41 scenarios. These include choosing a named profile, signing in with a temporary key, switching profiles and regions, cancelling, remembering a selection, unlocking a saved key, and handling a profile change before dispatch. A simulated CLI exercised the browser handoff. A separate unit-test executable sent four signed requests to a local Converse peer for two turns in the same project. The AWS JavaScript SDK read the same synthetic profile and independently reproduced all four request signatures. The released executable has no override for this peer.

The [ChatGPT terminal checks](terminal/gpt.json) covered 13 signed-out, consent and policy cases. The [direct-provider exercise](terminal/direct.json) covered 80 offline cases with a synthetic issuer and peer. The release independently reviewed the private repair made by a test executable built with the same checkpoint configuration. See the [test commands](../../docs/BUILD.md#automated-checks). These reports cannot establish live entitlement, successful SSO in a particular organization, model behavior or cost.

An earlier run of the ChatGPT fixture with unoptimized test dependencies during concurrent builds stopped at `single` with budget exit 3 before any peer call. The completed run used the documented test profile with optimized `ring`. These are distinct conditions. The earlier timeout is unresolved.

The [signed-out process trace](terminal/standalone.json) shows one process launch and zero network system calls for each of eleven commands, including missing Bedrock billing consent and a missing AWS profile. The [TLA+ account-switch model](../../formal/bedrock-login/README.md) checks permission and expiry between turns.

## Terminal responsiveness

Both runs used the same Linux x86-64 preview with a warm filesystem cache, a pseudo-terminal and 100 fresh processes per condition. Timings in milliseconds cover readiness and a single keystroke. No model or project launch is in these intervals.

| Condition | Ready p50 | Ready p95 | Echo p50 | Echo p95 |
| --- | ---: | ---: | ---: | ---: |
| [After compilation and emulation finished](terminal/quiet.json) | 0.759 | 1.474 | 0.078 | 0.437 |
| [Concurrent cross-builds and Windows emulation](terminal/idle.json) | 3.491 | 25.988 | 0.084 | 1.318 |

The cloud host was shared. The runs are observations under different loads, with no claim about the effect of a change to Bolt. The [comparative performance studies](../alpha12/RESULTS.md) used alpha.12.

## Platform checks

The [frozen inputs](inputs.json.gz) identify the 185 files used to check this controller. The [matrix](platforms/builds.jsonl) binds the six builds to the source revision and toolchain. The [individual IR inventories](ir/) record the modules. To check the records in this tree without running the packaged executables, use the command below.

```sh
python3 -EsB scripts/check_release13.py --records evidence/alpha13
```

| Platform | Scope |
| --- | --- |
| [Linux x86-64](platforms/linux-x86_64.txt) | Native smoke test |
| [Linux ARM64](platforms/linux-arm64.txt) | Emulated ARM Linux |
| [Windows x64](platforms/windows-x86_64.txt) | Wine on Linux |
| [Windows ARM64](platforms/windows-arm64.txt) | ARM Wine on emulated Linux |
| Apple Silicon and Intel Macs | Structural checks of both slices and the universal package |

The portability suite covers search, a private change, an independent check and export. It does not sign in to a provider. Two [offline guest tests](guest.txt) on Linux x86-64 covered multi-file Python, JavaScript and TypeScript imports and stopped launcher recovery. Native Windows and macOS validation is still open.

## Downloads

Choose the [app archive for your OS](../../docs/NATIVE_VALIDATION.md) or the [Mac installer](../../docs/MAC_INSTALLER.md). Verify the download against a trusted checksum list. Linux x86-64 project checks use a [separate guest](../../docs/RUNNER.md). The optional [Bolt Local companion](../alpha12/downloads/local/README.md) retains its original controller and version.

For independent readback of the full distribution, use the same [LLVM toolchain](../../docs/LLVM.md) and the exact matching archive pair. Keep the two archives with their respective checksum lists. Set `DIST` to the full distribution including the guest, `LLVM` to the combined IR ZIP and `READBACK` to a fresh report path. The [build guide](../../docs/BUILD.md#package-verified-builds) covers the capture and packaging steps.

```sh
python3 -EsB scripts/verify_release.py \
  "$DIST/Bolt-5.0.0-alpha.13-preview-all.zip" "$LLVM" --out "$READBACK"
python3 -EsB scripts/check_release13.py \
  --dist "$DIST" --apps "$DIST/apps" --llvm "$LLVM" --readback "$READBACK" \
  --require dist --require apps --require llvm
```

The audit lists checked and unexamined groups. Local digests detect mismatched files. They cannot authenticate a publisher. Keep the OS trust settings in place if your machine declines an unsigned download.

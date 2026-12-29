# Bolt 5.0.0-alpha.14

This unsigned preview adds provider suggestions to the composer. Type `/login`, then choose `/bedrock` or `/openai`. Both shortcuts also work directly.

## Sign-in

The terminal checks use temporary profiles and local fixtures for [Amazon Bedrock](terminal/auth.json) and [ChatGPT](terminal/gpt.json). They do not establish live account access, model availability or billing. [Permission picker captures](access/README.md) cover two widths.

## Platform checks

The [build records](platforms/builds.jsonl) cover six targets compiled from `00a93578bcead27b3740d873cd817b860ad6263a`. The frozen inputs are in `inputs.json.gz`. Check the records with `python3 -EsB scripts/check_release14.py` from the repository root.

Linux x86-64 runs natively. Linux ARM64 uses emulation. Windows uses Wine with emulation for ARM64. Both Mac builds receive structural checks. Installation on macOS and native Windows behavior remain unverified. The universal Mac installer is unsigned and unnotarized.

## Downloads

Compare the SHA-256 of your file with the checksum list alongside the website downloads. See [installation](../../docs/NATIVE_VALIDATION.md) and [reproducing the build](../../docs/BUILD.md). Performance measurements on the website remain tied to their original builds.

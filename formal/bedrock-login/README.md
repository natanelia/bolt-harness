# Switching an Amazon Bedrock connection

The [model](BedrockLogin.tla) starts with an authorized account and a saved selection. A developer selects a different IAM profile, SSO profile or pasted API key. Escape or denied consent must preserve the earlier connection. A session choice must leave the saved selection untouched. On success the new account starts without the old project's permission.

The next step may be a new question, a request without permission, or closing NymCode. A successful request may have one explicit follow-up under the same grant. Each request can encounter one change before dispatch. A logout, policy change or different project blocks every route. Profile file changes affect file-backed connections, a changed saved selection affects remembered connections, and this SSO example also has an expiry. The model checks that unrelated changes leave a valid request available.

The relevant code paths are [account selection](../../src/chat/login/bedrock.rs), [connection reset](../../src/chat/login.rs), [credential freshness](../../src/provider/bedrock/auth.rs) and [project permission](../../src/store/trust.rs). A route represents credentials, region and model together. The model omits parsing, terminal input, simultaneous filesystem writes and AWS behavior. It checks the finite decision rules. The [terminal fixtures](../../scripts/check_bedrock_login.py) exercise the implementation separately.

## Reproduce

Install the [locked checkers](../README.md#run-locally) and set `TLC` to the pinned JAR. Run from the repository root.

```sh
python3 -ISB formal/bedrock-login/check_profile.py --tlc-jar "$TLC"
```

The [paired report](BedrockLogin.report.json) records 424 generated states, 292 distinct states and depth 9 for each engine. The driver also checks 13 deliberately broken variants and four reachable traces, including expiry between turns. It compares the results and input digests to the recorded report. To write a separate result, add `--record /path/to/new.json`.

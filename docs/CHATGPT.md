# Sign in with ChatGPT

NymCode is a local, public OAuth client. `nymcode login` signs you into NymCode through the system browser. `nymcode ask`, `nymcode fix` and `nymcode run` use the direct ChatGPT provider by default. You can use all three without installing Codex, running a server or configuring an API key. [Plan permission](https://developers.openai.com/siwc/token-sharing-open-source) covers eligible Responses requests. It does not give NymCode access to your ChatGPT conversations.

## Test account access

After signing in, `nymcode doctor --live --probe-chatgpt ACCOUNT` requests the model catalog for that one NymCode profile with a ceiling of 25 seconds or the configured timeout, whichever is shorter. NymCode can unlock or refresh that profile. No inference request, model input, or repository bytes go to the provider. Success counts visible models. It leaves inference eligibility, available quota and charges unknown. The command rejects duplicate catalog keys and ambiguous visible model IDs. A plain `nymcode doctor` makes no network requests.

## Standalone terminal

In an extracted single-platform package, run `./nymcode` on Linux or macOS. Use `.\nymcode.exe` in PowerShell. The following commands sign in, check local status and list visible models. They make no inference request.

```sh
./nymcode login
./nymcode login status
./nymcode models
```

1. Run `nymcode login` in your own interactive terminal. If you already have a usable grant, NymCode shows it. Otherwise, continue with ChatGPT in your browser and choose the intended account and workspace. Your ChatGPT password stays in the browser.
2. Review the request to use your ChatGPT plan. Eligible model decisions can use your subscription or credits. Review limits at [ChatGPT usage](https://chatgpt.com/settings/usage). If the plan permission was declined, `nymcode login --enable-plan` opens the consent screen again on your request.
3. Check local state with `nymcode login status --json`, or query the account's visible model catalog using `nymcode models`. No inference happens in either command. On an agent task, `--model ID` selects the exact model. The default is `gpt-6.2-sol` from the [direct inference example](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference). If the account lacks access, choose a listed model explicitly. NymCode has no automatic upgrade or alternate billing route.
4. Use `--focus PATH` on a selected source file to supply its first excerpt in the first decision. For investigations and repairs, the model can search for up to four independent literals together. A unique short line can supply an [exact citation or edit handle](FILE_TOOLS.md#edit-from-an-exact-search-result).

In `nymcode tui`, `/show` prints your chosen profile alias, requested model, limits and selections. **Login unchecked** means NymCode has not opened the vault or asked OpenAI to confirm access for this preview. In `--bare` mode there is no implied profile. Use `--account NAME` for ChatGPT. See [your first investigation](FIRST_AGENT.md) for an example with a checkable answer.

**Optional live question.** Only submit this command if you approve sending the question, selected paths and source excerpts to OpenAI and using plan quota or credits. The decision limit bounds attempts and leaves the final charge unknown.

```sh
./nymcode ask "Where is delivery calculated? Cite the fee and waiver rules." --base examples/checkout --read shop/shipping.py --focus shop/shipping.py --max-decisions 3
```

For a private repair with the [Linux guest](RUNNER.md), try the included project. This also uses your selected provider. Only the pricing file can be edited.

```sh
./nymcode fix "Keep shipping separate from vouchers" --base examples/checkout \
  --file shop/pricing.py --read shop/shipping.py --focus shop/pricing.py --test tests/test_checkout.py --max-decisions 8 --max-edits 3
```

### First run on your platform

In a single-platform package, run `./nymcode login` in a Linux or macOS terminal. In Windows PowerShell, use `.\nymcode.exe login`. Run the command from a trusted installation folder outside your project. In the all-platform archive, stay at its root so the examples resolve. Replace `nymcode` in the examples with [the executable for your machine](../README.md#choose-a-build), such as `./bin/macos-universal/nymcode` or `.\bin\windows-x86_64\nymcode.exe`.

If the system browser does not open on this computer, run `nymcode login --no-browser` from a private terminal. Follow the one-time link in a browser on the same computer. Keep the terminal open until the result appears. Use the SSH instructions below for a remote terminal.

## Accounts and control

A saved repair branch belongs to the project and registered ChatGPT account that created it. NymCode privately binds the local vault host and verified issuer, client and subject to this project. Each task also pins its active sign-in. Sign in again with the same registered account to continue with a new grant. Reusing an alias for another account or replacing the vault cannot transfer that branch. Start a separate task to change accounts. A local review remains available under its normal evidence and retention rules.

During task planning, only the direct ChatGPT route reads registration metadata. Decryption, renewal and networking remain separate. Neither account tags nor provider credentials appear in public plans or receipts. A local [two-account fixture](../evidence/development/principal.json) tests renewed access, rejection before inference and independent access after a registration change. It does not establish entitlement to a live model.

| Command | Effect |
| --- | --- |
| `nymcode login --account work` | Create or reuse a separate local registration. Use the same `--account work` on status, models, tasks and logout. The name defaults to `default`. |
| `nymcode login --reauthorize` | Repeat sign-in for the selected registration. A different identity cannot replace it. Use a different local name for another user or workspace. |
| `nymcode login --passphrase` | Protect a new vault using a local passphrase. The original vault protection choice remains in effect on later runs. |
| `nymcode logout` | Stop local use and ask OpenAI to revoke the renewable session. The host and account registration remain for a future login. Other profiles remain signed in. |
| `nymcode check` | Validate a developer-supplied diff with no account or model. |

Sign-in requires an interactive stdin, stdout and stderr. Subscription access is disabled in detected CI environments. An interactive passphrase vault needs terminal input on later tasks. NymCode never reads a password from flags, piped input or environment variables. Keep tokens, browser links, authorization codes and passphrases private.

On a remote Linux or macOS host, forward the exact loopback port, for example `ssh -L 127.0.0.1:1455:127.0.0.1:1455 user@host`. Run `nymcode login --no-browser --port 1455` in that terminal. Open the private link on your own computer. Both ends must use the same free port. The short-lived listener accepts only the `127.0.0.1` callback. Never expose it on the LAN. A private link can remain in scrollback. Avoid recorded or shared terminals.

## Local status and recovery

| `result.login` | Meaning and next action |
| --- | --- |
| `chatgpt` | A local plan grant is stored. Live entitlement, account limits and remaining credits are unknown. |
| `renewal_due` | The stored session needs renewal. The next authorized network operation attempts it once. |
| `signed_out` or `expired` | Run `nymcode login` to continue. |
| `plan_disabled` | Identity alone cannot authorize inference. Request permission with `nymcode login --enable-plan` if intended. |
| `unknown` | A credential change may have been interrupted. Check ChatGPT settings and authorize again. |
| `signed_out_unconfirmed` | The local session is gone. Server-side revocation could not be confirmed. Disconnect NymCode in ChatGPT settings. |

The first two local states return exit 0. Other observed states return 4. A locked or damaged vault can block a command with exit 2. Lost acknowledgement of a refresh, revocation or model request can return 6. Review usage before taking another action. NymCode preserves the unresolved task receipt and never retries that decision automatically. A new task has a new budget.

## What the direct provider sends

NymCode follows OpenAI's [public-client sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), [account management](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions) and [preview limits](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations). First registration uses a stable per-installation host ID, a fresh state, nonce and PKCE S256 challenge. Returning authorization uses the issued client ID. NymCode checks the issuer, audience, signature, expiry and nonce before installing credentials. Both plan and resource grants are required. It ignores API-key variables, provider overrides and proxy settings and refuses redirects.

The encrypted vault is separate from `--state`, in `~/.nymcode-auth` on Unix or `%LOCALAPPDATA%\.nymcode-auth` on Windows. Its key uses macOS Keychain, Windows DPAPI, Linux Secret Service through `/usr/bin/secret-tool` or an interactive passphrase. The local profile alias, registration ID, identity digest, expiry and permission flags remain metadata. Protect the entire directory. NymCode serializes token rotation across processes using the same profile. A lost renewal response makes the saved token unusable until you sign in again.

A task shows the account alias, model, exposure, selected files, checks and limits before inference. The request includes NymCode's instructions and action schema, your goal, approved path metadata, recent requested excerpts and check summaries. If you select add-ons, NymCode can send the full text of your selected skills, descriptions of available tools and results from Code Mode, extensions and MCP. In chat, review `/show` and `/addons` before submitting a task. `/addons clear` removes selections for future tasks. It cannot recall previously sent data.

Direct HTTPS requests go to `api.openai.com/v1/responses` with `store: false` and `stream: true`. Each request supplies its own context. This setting concerns Responses storage. OpenAI's applicable retention terms still apply. Avoid sending confidential material without authorization. The project cannot choose the issuer, destination or credentials.

NymCode accepts only one complete, consistent action after matching the streamed message, usage and final response. Native tools and partial arguments have no execution authority. The receipt includes the selected model and profile, request count and reported tokens. A lost response can still consume quota. Reported tokens and local timing cannot establish the final bill.

## What can be reused

NymCode sends the fixed policy as the first developer message and the task as a separate user message. A file's text cannot insert a developer message. For one route and help setting, a change among Read only, Trusted, Sandboxed and Full access preserves the policy and action schema. The current permissions stay in the task, and NymCode checks them at dispatch. Revoking project access also clears local conversation memory. It cannot recall information already sent.

The [OpenAI prompt caching guide](https://developers.openai.com/api/docs/guides/prompt-caching/) describes how GPT-6.2 and newer models place top-level instructions after cacheable input. Leading developer messages can participate in automatic reuse. The default policy is implicit. NymCode does not opt into a longer cache lifetime, add padding, send a cache identifier or store server conversations. Model minimums, routing, retention, intervening changes and a cold start can prevent hits. The wire tests establish the structure and stable bytes. An actual hit needs a provider report.

Use `/cache` to see the share of input tokens read from cache, the number of requests with any hit, how many requests reported counters and the number of tokens written. A hit can cover a small part of a prompt. An asterisk means partial coverage. Add `cache-hits cache-coverage cache-share cache-writes` to `/statusline` for continuous reporting.

**Optional prefix caching.** In an ordinary ChatGPT project chat, use `/permissions` to select access, then `/cache prefix` to request explicit breakpoints after the fixed policy and the stable portion of the current request. Changing observations, quotas and retry advice stay beyond the last write. Both pieces of the user message retain their original authority. **Cache writes can cost more** and the service can reject or miss a breakpoint. This choice currently recognizes `gpt-6.2-sol`, `gpt-6.2-astra` and `gpt-6.3-astra`. Check account terms before enabling it. The test route validates request structure and accounting only.

Use `/cache auto` to return to automatic behavior. Neither command sends a model request. A deliberate permission change in this chat keeps the preference while NymCode checks current access on every task. The authorized context may change. Revocation, `/forget`, a different account or project, and session exit clear the preference. Explicit selections outside ordinary project chat keep the default. A rejected explicit request never silently retries with a different policy.

In Sandboxed, the list of open copies changes as NymCode reads files. The serializer places this list after the stable breakpoint. The [offline client test](../scripts/check_cache_chat.py) checks the policy, tool schema, breakpoint positions, request count and replay across permission changes. These synthetic results cannot establish a provider cache hit rate.

Explicit project receipts include `chatgpt.prefix_cache: true`. Earlier receipts and ordinary implicit requests omit that field. Reports and receipts distinguish reads from writes.

| Receipt field | Meaning |
| --- | --- |
| `input_tokens` | Total reported input, including reused tokens and writes |
| `cached_input_tokens` | Input read from cache |
| `new_input_tokens` | Input minus reads, including cache writes |
| `cache_write_input_tokens` | Tokens written to cache |
| `ordinary_input_tokens` | Input minus reads and writes |
| `cache_write_tokens_details` | Reported 30-minute and 12-hour write counts when every reported turn supplies the split |
| `cache_write_reports`, `cache_lifetime_reports` | Number of usage records with those optional details |

A missing breakdown stays unknown. Check `token_coverage` for missing attempts before comparing totals. Reported usage does not identify a final charge. Subscription and credit rules depend on the plan. The [preview requirements](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations/) and caching guide were checked on 27 December 2026.

## Check the integration

The endpoints compiled into this build match the issuer, authorize, token, revocation and key URLs in OpenAI's [public OpenID configuration](https://auth.openai.com/.well-known/openid-configuration) checked on 24 December 2026. The issuer advertises the code flow, S256 and RS256. NymCode uses the [documented public-client registration and plan scopes](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) for this preview. Checking public metadata does not establish access for an account or workspace.

The [test guide](BUILD.md#test-direct-chatgpt-sign-in) describes the local issuer, model catalog, streamed decisions and protected repair. The fixture uses an empty executable search path and no real account. See the [results](../evidence/alpha6/RESULTS.md) for the commands and operating systems exercised.

For callers that already supply their own model, see [optional Codex connections and the session protocol](CODEX.md).

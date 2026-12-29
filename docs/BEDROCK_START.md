# Use Amazon Bedrock in NymCode

Open NymCode in your project. Type **`/login bedrock`** or choose **Amazon Bedrock** from `/login`.

1. Choose your AWS profile. Type part of its name to filter the list or move with the arrow keys. For a name that begins with an account number, keep typing the digits. Press Ctrl+U to clear the filter. If you use AWS IAM Identity Center, NymCode offers to open your browser when the session needs a refresh.
2. Check the region and choose a model enabled for your account. To use another one, choose **Enter a model or inference profile ID**. You can also change the region.
3. Confirm the profile, region, model and AWS charges. Choose **Use and remember selection** to keep these choices for later. In a new chat, `/login bedrock` offers your saved selection. Press Esc to leave an existing connection unchanged.

**AWS bills model calls separately from ChatGPT.** Connecting makes no inference request. AWS CLI may contact AWS to obtain credentials. Once you confirm, model calls in this chat have no hard dollar cap. A task can send your message, permitted code, recent context, paths and tool results to AWS. Inference profiles may route requests across regions.

Choose `/permissions` and **Read only** to explore a project first. Try asking “Where do we calculate shipping?” This is a billable request. Ordinary follow-up questions reuse your project permission while the account, model, project and grants still match. You can change permissions between requests.

## Already use AWS?

NymCode reads the standard [AWS configuration and credentials files](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html) when you open the Bedrock picker. It leaves those files alone. A named profile can keep its region in `~/.aws/config` and keys in `~/.aws/credentials`. Windows uses the corresponding files under the user profile.

| Your setup | What to choose |
| --- | --- |
| Long-lived IAM keys, temporary keys with a session token, or a Bedrock bearer key | Select the named or default profile. NymCode handles these directly. |
| [IAM Identity Center](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html), a cached AWS login, or an assumed role with a supported source profile | Select the profile. Install a current [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) with `configure export-credentials`. NymCode can open browser sign-in for the SSO source. For an expired AWS login, refresh it in AWS CLI. |
| Credentials already in the terminal | Choose **AWS credentials from this terminal** or **Bedrock key from this terminal**. This is optional. |
| A [Bedrock API key](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html) | Choose **Paste a Bedrock API key**. Paste only at the hidden prompt. Use it for this chat or choose to save it encrypted in NymCode’s local vault. |

For a profile, NymCode saves the selection without copying AWS credentials into its vault. The active connection keeps credentials in process memory. For a saved pasted key, NymCode uses its existing secure storage and may ask for a local passphrase. Never put a secret into the chat composer, command arguments or a project file.

NymCode respects `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` with absolute paths. `AWS_PROFILE` or `AWS_DEFAULT_PROFILE` highlights a preferred profile. `AWS_REGION` or `AWS_DEFAULT_REGION` can supply a region for a new selection. Explicit launch settings and saved choices take precedence over these region defaults. NymCode displays the destination before you confirm.

## Change or disconnect

- `/login status` checks the active connection locally. It cannot guarantee access to a model.
- Use `/login bedrock` again to change the model, region or account. A temporary choice can leave your saved selection in place. Switching providers starts with fresh model context and permissions.
- With Bedrock active, `/logout` disconnects and removes the active saved sign-in if it still matches. `/logout bedrock` explicitly removes the saved Bedrock sign-in. Both leave AWS files and AWS sessions intact. Revoke keys or end SSO sessions separately in AWS.
- `/exit` closes the chat. A saved selection never authorizes background inference.

## Troubleshooting

**Missing profile.** Open NymCode in a project separate from your AWS files. NymCode reads regular files outside the project, up to 512 KiB each. It rejects links and ambiguous configuration. On Unix, use files you own with no group or other write permission. Shared-file discovery is off in `--bare`. A config with only a region can supply a default for a pasted key.

**Profile requires a helper.** NymCode looks for AWS CLI v2 in standard installation locations, including Homebrew and Windows Program Files. NymCode skips project executables. Custom credential processes, web identity, metadata services, interactive MFA prompts and CLI plugins are outside this sign-in flow. Settings such as custom endpoints, trust roots or executable helpers can prevent CLI-assisted login. Use a standard profile, temporary AWS credentials or a Bedrock key instead. With a remote terminal, complete AWS SSO outside NymCode first.

**Model denied.** Check IAM permission to invoke the model, your AWS session, the [supported commercial region](../src/provider/bedrock.rs), and the model’s support for [Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) with named tool choice. The shortcuts are suggestions. Enter a model or inference profile ID directly if needed. URLs, ARNs and display names are unsupported.

**Credentials changed.** Reconnect after editing the AWS files or refreshing expired credentials. A continuation or fork needs the original credential identity. Start a new task after rotating credentials. If a response was lost, check AWS usage before trying again.

## Automation

For a noninteractive job, explicitly select `--provider bedrock --aws-profile NAME --model MODEL_ID --allow-metered`. Add `--region REGION` if the profile has no supported region. The flag authorizes billable requests without an invoice ceiling. The named profile must be ready to use without interactive sign-in. Jobs without `--aws-profile` still require `AWS_BEARER_TOKEN_BEDROCK` from a trusted environment. A missing key cannot silently send a job to a different account.

Use a separate [rate sheet and budget](BEDROCK_BUDGET.md) for shared local estimates or explicit cache checkpoints. These launches pin the route and keep per-request review.

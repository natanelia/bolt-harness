# Start a chat with Amazon Bedrock

Bolt can send your request, selected code and tool results to Amazon Bedrock. AWS charges your AWS account. ChatGPT sign-in and subscription credits do not cover this route. The `--allow-metered` flag gives Bolt permission to use paid inference **without a hard dollar cap**.

## Before you start

1. In the [Amazon Bedrock console](https://console.aws.amazon.com/bedrock/), choose a region where your account can invoke the model. Use a model that supports Converse and named tool choice. Copy its model ID or inference profile ID. Bolt does not accept an ARN, a display name or a URL. Cross-region inference profiles can route requests to other regions.
2. Use the console’s **API keys** section to generate a [short-term Bedrock API key](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html). Keep the key out of chat, command history, project files and source control. Check which AWS account you are using. Bolt cannot identify it from the key.
3. Open Terminal in your project. Run `bh --version` to confirm which executable is active. With a portable download, use the full path of the extracted `bh` or `bh.exe` wherever the examples use `bh`.

## Mac with the default zsh shell

Paste this block into Terminal, then respond to the three prompts. The key is hidden when typed and the variable is scoped to the subshell. Your terminal won’t display dots while you enter it.

```zsh
(
  read -r "region?AWS region (e.g. us-east-1): " || exit 1
  read -r "model?Model or inference profile ID: " || exit 1
  read -rs "AWS_BEARER_TOKEN_BEDROCK?Bedrock API key (hidden): " || exit 1
  echo
  export AWS_BEARER_TOKEN_BEDROCK
  bh chat --provider bedrock --region "$region" --model "$model" --allow-metered
)
```

## Using a secret manager on any platform

Have your trusted secret manager set `AWS_BEARER_TOKEN_BEDROCK` in the environment for the Bolt process. Replace the region and `YOUR_MODEL_ID` with your actual values.

```sh
bh chat --provider bedrock --region us-east-1 --model YOUR_MODEL_ID --allow-metered
```

## In Bolt

Confirm the Bedrock model and metered charges before sending a message. Choose `/permissions` and **Read only** to start. A local `/help` or `/find` does not call AWS. A natural-language task such as “Where is shipping calculated?” can send data to AWS and incur charges. Use `/exit` to quit. `/login` signs in to ChatGPT.

- **Missing key** — Bolt reads `AWS_BEARER_TOKEN_BEDROCK`. An AWS CLI profile alone is insufficient. A rotated key requires a new task.
- **Access denied or model unavailable** — check the region, key expiry, IAM permissions, model access and support for named tool choice. Use an inference profile ID if the model requires one.
- **Cost control** — a [local budget file](BEDROCK_BUDGET.md) can limit Bolt’s estimate. AWS determines the bill. Review your AWS usage before retrying after a lost reply.

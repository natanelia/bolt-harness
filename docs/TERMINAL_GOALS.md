# Your first task in Bolt

Open Bolt in a project folder. At a fresh prompt, describe what you want. Bolt can find the code, edit a private copy and run an approved test. You review the result. Your working files stay where you left them.

## Connect ChatGPT

In a ChatGPT session, type `/login status` to check the saved sign-in locally. If you’re signed out, type `/login`, check the profile name and type the confirmation code shown by Bolt. Finish sign-in in your desktop browser. Enter your ChatGPT password only there. Bolt may ask for a separate local passphrase.

Sign-in sends no project code and makes no model request. A saved login doesn’t guarantee model access. Tasks can use subscription quota or credits. Bolt connects directly to ChatGPT without the Codex CLI. [Account and browser help](CHATGPT.md)

## Try the checkout example

Open Bolt in the bundled [checkout folder](../examples/checkout/). When you see **No files selected**, try one of these requests.

> Why does a $30 voucher erase shipping on a $24 order? Show me where it happens.

> Make vouchers cover items only. Keep shipping free when the original subtotal is at least $50.

1. Check the folder. Type **1** for a read-only answer or **2** for a private change, then press Enter. This allows a local preview of up to 64 supported files totaling 384 KiB, including untracked code.
2. Review the file list, proposed test, provider and limits. **Read** means Bolt may inspect the file. **Edit copy** also permits a private edit. The provider can receive your request, selected code and tool results.
3. Type the fresh code and press Enter to approve this request. Pasting is disabled. Press **Ctrl+C** to cancel. Bolt checks that the files and permissions still match before it starts.

Bolt should find the calculation in `shop/pricing.py`. After the fix, the customer still owes **$5.50** for shipping. For a checked repair, look for `tests/test_checkout.py` in the preview.

Project tests require the [Linux x86-64 test guest](RUNNER.md#install-the-separate-guest). If a required test can’t run, Bolt stops. If the preview says **unverified proposal only**, you can inspect an edit without a passing test result.

## Review the result

Bolt shows the answer or changed lines automatically. Use `/review` for the full diff and `/why` for evidence and timing. `/accept` records a local decision. To save a verified patch and its inverse, use `/export` with a new directory outside the project and confirm the destination. Neither command installs changes.

For larger projects, narrow the selection with `/context src` for questions or `/scope src` for changes. Explicit selections stay active. Check them with `/show` before submitting. With files selected, a plain question starts an investigation and `/fix` followed by a goal starts a private change. Use `/clear` to clear the selection, checks and add-ons.

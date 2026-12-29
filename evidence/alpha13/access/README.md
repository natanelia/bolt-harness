# Work across folders without changing either checkout

After connecting your model, type `/permissions`. Choose **s** for **Sandboxed**. Bolt can inspect eligible source across folders and draft changes in private. The setting lasts for this chat. The selected model can receive your request, source and tool results.

![Permissions in the Linux terminal. Read only and Trusted are remembered for this project. Sandboxed and Full access last for this chat.](desktop/permissions.svg)

Type `Why is shipping free? @../billing/` and press **Tab**. The example starts in a checkout next to a billing folder. Choose a file with the arrow keys. **Esc** closes the list.

![A neighboring billing folder in the file picker with fees.py selected.](desktop/picker.svg)

Press **Tab** again to fill in the reference. The request stays editable. **Enter** sends it.

![The same unsent prompt now contains the relative reference to fees.py. Sandboxed appears first in the status bar.](desktop/filled.svg)

## Narrow terminal

[Choose access](narrow/permissions.svg) · [Find a file](narrow/picker.svg) · [Edit before sending](narrow/filled.svg)

The [capture script](../../../scripts/render_access.py) drove the alpha.13 Linux release in an 80-column and a 52-column pseudoterminal with an offline demo profile. It stopped before sending the prompt. No inference or project script ran. The SVGs reproduce the displayed cells using a dark terminal palette. [Desktop record](desktop/capture.json) · [Narrow record](narrow/capture.json) · [Earlier source access checks (alpha.12)](../../alpha12/runtime/README.md)

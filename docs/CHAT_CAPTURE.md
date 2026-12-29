# Capture NymCode chat on a disposable project

[render_chat.py](../scripts/render_chat.py) records four static SVGs from real Linux pseudo-terminals. It uses Python 3.11 or newer, a trusted Linux `5.0.0-alpha.16` executable and the repository's [local peer](../integrations/local/serve.py) in fixture operation. The peer proposes fixed tool calls and answers. NymCode performs the reads, edits, save, display and receipt replay. **No live inference or project tests run.**

## Reproduce offline

Run from the checkout root in an unmanaged test environment with PTYs, a writable short temporary path and local Unix sockets. Set `NYMCODE` to the matching executable. Both output directories must be new.

```sh
NYMCODE=/absolute/path/to/nymcode
OUT=$(mktemp -d)
python3 -EsB -m unittest discover -s scripts -p test_render_chat.py
python3 -EsB scripts/render_chat.py "$NYMCODE" --out "$OUT/desktop"
python3 -EsB scripts/render_chat.py "$NYMCODE" --columns 52 --out "$OUT/phone"
printf '%s\n' "$OUT"
```

Each directory contains `welcome.svg`, `answer.svg`, `draft.svg`, `patch.svg` and `capture.json`. The default PTY has 80 columns. Desktop widths from 72 through 86 also work. The 52-column phone version uses a narrower terminal and a fresh run, so NymCode wraps the message and changes the toolbar itself. Use this version on small screens. Serve the SVGs as `image/svg+xml`. A direct link to each file lets readers open, zoom and save it.

To check reproducibility with the same executable and driver, capture into another new directory.

```sh
python3 -EsB scripts/render_chat.py "$NYMCODE" --out "$OUT/repeat"
diff -r "$OUT/desktop" "$OUT/repeat"
```

## What the screens show

| Image | Recorded behavior |
| --- | --- |
| Welcome | A fresh, signed-out launch in `checkout`. The default model label describes a configuration. No account was accessed. |
| Answer | In a separate local chat, the fixture selects Trusted once for the disposable project. An ordinary question triggers two reads. The answer cites `shop/pricing.py:6` and `shop/shipping.py:4`. Both references are checked against the original bytes before the next turn. |
| Patch | A second message in that chat asks to discount items only. NymCode edits the calculation directly in the disposable checkout. The receipt reports `partial`, one edit, zero checks and a project write. The screenshot retains both **Unverified patch** and **Saved to project**. |
| Draft | Select **Sandboxed** in the same conversation. Ask for a $6 fee in `../billing`. NymCode shows a private edit to `fees.py`. The driver checks the receipt for a private edit with zero checks and compares both folders with the exact pre-request bytes. |

The fixture shortens the pricing function in [the checkout example](../examples/checkout) so the entire diff fits a phone. A $24 subtotal and $5.50 delivery charge together cost $29.50. Originally a $30 voucher covers both. The change adds delivery after applying the voucher. There is no test file in this disposable checkout. The driver checks both projects byte for byte and independently reads all three receipts. The earlier citations describe the pre-edit view.

Use a visible caption such as “Recorded in NymCode with a scripted local peer. The checkout fix was saved to a temporary project. The billing edit stayed private. Neither change was tested.” Keep the status and disclosure visible with the download.

## Fidelity and privacy

The capture keeps the welcome screen or the complete submitted turn through the next empty composer. Earlier scrollback, permission setup and unused terminal rows are outside that crop. The renderer reads NymCode's UTF-8 letters, SGR colors, column movements and cursor position. It uses a dark terminal palette, xterm indexed colors, system monospace fonts and a bar cursor. It draws box glyphs to the cell edges. Fonts may vary by device.

[The composer reader](../scripts/bench_typing10.py) independently checks the editor cells. An allowlist rejects unexpected visible text or terminal controls. SVGs contain only escaped text and local drawing primitives. No script, links, embedded fonts, user profile, prompts from another session or raw terminal log are needed. The driver gives both processes a temporary home and an empty executable search path. An ephemeral random key authenticates the fixture socket. It is never included in the saved files.

The JSON records the binary, driver and image SHA-256 digests, dimensions, cursor positions and observed outcomes. This lets reviewers match a capture to its executable. It cannot authenticate a publisher or establish live model quality.

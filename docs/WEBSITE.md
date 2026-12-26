# Bolt website

The site is static. Open [index.html](../website/index.html) directly to use the example, inspect measurements and read the quickstart offline. The page needs no build step, account or external API. Release archives and the raw measurement download are staged separately under `website/downloads/`.

To see the optional glass effect, serve just the website directory from the repository root.

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory website
```

Open [the local page](http://127.0.0.1:8000/). The header uses a native CSS backdrop immediately. The local Liquid Glass engine adds a highlight after the page loads on supported WebGL2 browsers. File URLs, reduced motion, reduced transparency, forced colors and data saver skip this enhancement. Keyboard navigation, downloads and the example work independently.

## Check the demo

The browser models the six cases in [acceptance.json](../tests/fixtures/lanes/acceptance.json). It never executes a patch. When updating the fixture, update the data and diffs in [bolt.js](../website/bolt.js) and the initially visible change in [index.html](../website/index.html).

| Selected patch | Passing cases in fixture order | Expected result |
| --- | --- | --- |
| [Clear all links](../tests/fixtures/lanes/clear.patch) | 3, 6 | Rejected. A → C disappears. |
| [Edit in place](../tests/fixtures/lanes/mutate.patch) | 2, 6 | Rejected. The original map changes. |
| [Filter both ends](../tests/fixtures/lanes/correct.patch) | 1–6 | Verified for these six examples. |

Use **Copy patch** to compare the exact unified diff with the fixture. Expand **Inspect the six checks** to see each outcome and the matching `bh check` command. Running that command requires the [offline Linux x86-64 guest](RUNNER.md). The Python examples come from the [CLI acceptance exercise](../scripts/check_lanes.py).

## Validate the site

Run `python3 scripts/check_website.py` from the repository root for a standard-library check of local links, anchors, release filenames and patch text. The script reports missing downloads during development.

- Add `--browser` for keyboard, clipboard, demo, navigation, narrow layout and no-script download tests. Install the optional Python Playwright package and Chromium first. Use `--chromium PATH` to choose the browser. The checks intercept requests and serve local files in an isolated browser profile. They use a test clipboard and disable WebGL.
- Add `--require-downloads` once the release files are staged. Each linked archive must match its entry in `downloads/SHA256SUMS`. This checks file integrity against the local list. It cannot authenticate the publisher.

## Runtime assets

- The Bolt mark, circuit traces and exploded processor illustration are original artwork for this site. The 1512 × 1512 transparent WebP was rendered in Blender Cycles. The browser draws a single image and SVG traces.
- Geist and Geist Mono Latin variable WOFF2 files come from Fontsource 6.0.0. Both ship with the [Geist](../website/assets/geist-OFL.txt) and [Geist Mono](../website/assets/geist-mono-OFL.txt) SIL Open Font Licenses.
- [Liquid Glass UI](https://liquidglass.onemorethink.dev/) supplies the optional optical layer. Retain the [bundled notices](../website/assets/glass/NOTICE.txt) with the browser assets.

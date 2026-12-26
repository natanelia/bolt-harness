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

## Inspect a recorded repair

The [checkout comparison](../website/checkout.html) uses the [recorded rechecks](../evidence/alpha7/pricing/README.md). Select **Free shipping** or **Empty cart** with a mouse, touch or the arrow keys. Inspect both changes and expand the 18 additional examples. The controls work without JavaScript.

The [renderer](../scripts/checkout_story.py) checks both suite counts, the two failing totals, the delivery and the complete ordered observation digests. It inserts escaped code and table cells into the [page template](../scripts/checkout_template.html). Regenerate that page together with the measurement charts. The ZIP includes both patches, the added function contract and each recheck trace.

## Validate the site

Run `python3 scripts/check_website.py` from the repository root for a standard-library check of local links, anchors, release filenames and patch text. The script reports missing downloads during development.

- Add `--browser` for keyboard, clipboard, demo, navigation, narrow layout and no-script download tests. Install the optional Python Playwright package and Chromium first. Use `--chromium PATH` to choose the browser. The checks intercept requests and serve local files in an isolated browser profile. They use a test clipboard and disable WebGL.
- Add `--require-downloads` once the release files are staged. Each linked archive must match its entry in `downloads/SHA256SUMS`. This checks file integrity against the local list. It cannot authenticate the publisher.

## Reproduce the charts and portable download

Use Python 3.11+ on Linux from the complete repository. The [site generator](../scripts/site_evidence.py) checks the [recorded CLI runs](../evidence/alpha7/cli/README.md) and [file tools](../evidence/alpha7/files/README.md) against the measured builds. It checks the plain HTML metrics and the interactive series using the same [100 prompt pairs](../evidence/alpha7/terminal/README.md). The raw ZIP also carries the 500-pair confirmation run. Run `python3 -EsB scripts/site_evidence.py` to check for drift without writing anything.

After reviewing new results, use `python3 -EsB scripts/site_evidence.py --write` to update the figures. Review the diff and commit it with its evidence before [packaging the CLI](BUILD.md#package-verified-builds). For an already packaged build, use fresh filenames for both ZIP outputs below.

```sh
python3 -EsB scripts/site_evidence.py --archive dist/bolt-measurements.zip
python3 -EsB scripts/package_site.py --distribution dist/alpha7 \
  --measurements dist/bolt-measurements.zip \
  --out dist/Bolt-5.0.0-alpha.7-website.zip
```

The [packager](../scripts/package_site.py) compares each committed asset with the source bundle. It matches the entire raw measurement set to the source, then verifies all archived bytes. The resulting static site includes five platform builds, the offline Linux guest, source, measurement data and a checksum list. Serve the extracted website directory alone. The command creates a local ZIP and makes no publication request.

## Runtime assets

- The Bolt mark, circuit traces and exploded processor illustration are original artwork for this site. The 1512 × 1512 transparent WebP was rendered in Blender Cycles. The browser draws a single image and SVG traces.
- Geist and Geist Mono Latin variable WOFF2 files come from Fontsource 6.0.0. Both ship with the [Geist](../website/assets/geist-OFL.txt) and [Geist Mono](../website/assets/geist-mono-OFL.txt) SIL Open Font Licenses.
- [Liquid Glass UI](https://liquidglass.onemorethink.dev/) supplies the optional optical layer. Retain the [bundled notices](../website/assets/glass/NOTICE.txt) with the browser assets.

# Bolt website

The site is static. Open [index.html](../website/index.html) directly to use the example, inspect measurements and read the quickstart offline. The page needs no build step, account or external API. Release archives and the raw measurement download are staged separately under `website/downloads/`.

To see the optional glass effect, serve just the website directory from the repository root.

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory website
```

Open [the local page](http://127.0.0.1:8000/). The header uses a native CSS backdrop immediately. The local Liquid Glass engine adds a highlight after the page loads on supported WebGL2 browsers. File URLs, reduced motion, reduced transparency, forced colors and data saver skip this enhancement. Keyboard navigation, downloads and the example work independently.

## Download and study versions

The five-CLI comparison and [Inside Bolt](../website/measurements.html#lab) open on **5.0.0-alpha.8**. The download is **5.0.0-alpha.9**. Both charts cover earlier builds. Choose **Study** or **Tool study** to switch both charts to **5.0.0-alpha.7** at `53bdf00`. The workload, metric and inspected run stay selected. Each study uses separate launches. The [first prompt summary](../website/measurements.html#prompt) and homepage always use the same 100 alpha.8 launches of `bh` without arguments. The checkout rechecks use alpha.7.

Inside Bolt shows the paired prompt launches, six file search workloads and a read of eight excerpts from one 32 MiB file. Select **Search** to explore both large files and directories. In **Terminal**, each study has its own reference build. Alpha.8 compares with the alpha.7 release. Alpha.7 compares with the earlier build at `fdf7b23`. Memory is proportional set size at the prompt, measured in the same launches as the timings.

The source ZIP includes the raw CLI records under `evidence/alpha8/cli` and `evidence/alpha7/cli`. Run `./compare.sh --recorded` or `./compare.sh --recorded-alpha7` on Linux to read one set offline. The first-screen chart labels the screen each CLI reached. A warning only counts as a diagnostic. Read and edit show four clients because Antigravity had no matching offline provider for those tests. A missing measurement displays a reason and a dash.

In **Agent tools**, select **Extensions** and expand **Try it locally**. The example calls `source.definition` directly on a single selected file. It works with a reviewed pack while freeform Code Mode remains off. The other tabs show an approved MCP handbook lookup, a two-file Code Mode program and a skill preview. Native radios and disclosure controls work with the keyboard and without JavaScript. The session instructions in the FAQ explain the 50-checkpoint window and how to reopen a session.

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

Use Python 3.11+ on Linux from the complete repository. Run both checks to detect drift without writing anything.

```sh
python3 -EsB scripts/site_cli.py
python3 -EsB scripts/site_evidence.py
```

The [current chart generator](../scripts/site_cli.py) checks the five [alpha.8 reports](../evidence/alpha8/cli/) against the Linux release, command drivers and recorded host. It checks the [paired terminal report](../evidence/alpha8/terminal/start.jsonl) before rendering median and p95 values for time and PSS. It binds all seven [file reports](../evidence/alpha8/files/) to the same Linux release and Codex executable as the CLI comparison. The source ZIP contains all 13 reports. The [archive generator](../scripts/site_evidence.py) checks the [alpha.7 CLI runs](../evidence/alpha7/cli/README.md), [file tools](../evidence/alpha7/files/README.md) and [100 prompt pairs](../evidence/alpha7/terminal/README.md). The separate raw ZIP preserves the alpha.7 data and its 500-pair confirmation run.

After reviewing new results, add `--write` to the corresponding command to update that study. Review the diff and commit it with its evidence before [packaging the CLI](BUILD.md#package-verified-builds). For an already packaged build, use fresh filenames for both ZIP outputs below.

```sh
python3 -EsB scripts/site_evidence.py --archive dist/bolt-measurements.zip
python3 -EsB scripts/package_site.py --distribution dist/alpha9 \
  --measurements dist/bolt-measurements.zip \
  --out dist/Bolt-5.0.0-alpha.9-website.zip
```

The [packager](../scripts/package_site.py) compares each committed asset with the source bundle. It matches the current CLI, prompt and file reports and the archived measurements to the source, then verifies all archived bytes. The resulting static site includes five platform builds, the offline Linux guest, source, measurement data and a checksum list. Serve the extracted website directory alone. The command creates a local ZIP and makes no publication request.

## Runtime assets

- The Bolt mark, circuit traces and exploded processor illustration are original artwork for this site. The 1512 × 1512 transparent WebP was rendered in Blender Cycles. The browser draws a single image and SVG traces.
- Geist and Geist Mono Latin variable WOFF2 files come from Fontsource 6.0.0. Both ship with the [Geist](../website/assets/geist-OFL.txt) and [Geist Mono](../website/assets/geist-mono-OFL.txt) SIL Open Font Licenses.
- [Liquid Glass UI](https://liquidglass.onemorethink.dev/) supplies the optional optical layer. Retain the [bundled notices](../website/assets/glass/NOTICE.txt) with the browser assets.

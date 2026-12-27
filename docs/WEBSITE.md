# Bolt website

Open [index.html](../website/index.html) directly for the offline preview of **Bolt 5.0.0-alpha.9**. The site needs no build, account or model. Release files are staged separately in `website/downloads/`.

## Three independent requests

[See Bolt in action](../website/index.html#demo) shows one user request per project. The remaining lines describe Bolt’s work. The browser runs no project code. Without JavaScript, all three examples remain visible.

- **Fix a bug** shows a checkout repair using a simulated model on Linux. The [alpha.9 record](../evidence/alpha9/offline/repair.json) ties the one-line change to the original failure, corrected $5.50 shipping charge and four passing tests. The independent checker graded the same patch.
- **Build a feature** shows a two-file catalog change. The [saved receipt](../evidence/mcp-session/catalog-patch/receipt.json) and [seven checks](../examples/catalog/acceptance.json) support the search results. Searching for “cafe” finds Café noir and Ice CAFE while inactive Café latte stays hidden.
- **Explore code** explains how a slash in a product ID changes a URL. Keep the cited line in [route.mjs](../examples/web/src/route.mjs) and both paths consistent with the [web example](../examples/web/acceptance.json). No files change.

The separate [checkout comparison](../website/checkout.html) uses [alpha.7 rechecks](../evidence/alpha7/pricing/README.md). Both patches passed four original tests. Two of 18 additional cases distinguished them. Edit [the template](../scripts/checkout_template.html) and regenerate the page with `site_evidence.py --write`.

## Read the benchmarks

[Study](../website/measurements.html#compare) compares Bolt, Codex, Claude Code, Antigravity and Pi. [Tool study](../website/measurements.html#lab) covers startup, six search workloads and eight excerpts from a 32 MiB file. Both selectors start on alpha.9 at `f0a380a` and independently offer alpha.8 and alpha.7. Antigravity lacked a matching offline provider for the read and edit trials. Its rows show why those values are missing. These workloads cannot predict time to a correct fix.

The homepage and [first prompt table](../website/measurements.html#prompt) use the same 100 default launches with warm caches on Linux x86-64. Median time was 0.59 ms and median proportional set size was 1.05 MiB. No model ran. The five-CLI screen test and the alpha.9 peak RSS read trial use separate launches.

The source ZIP includes records for all three releases under `evidence/alpha9`, `evidence/alpha8` and `evidence/alpha7`. The separate `bolt-measurements.zip` preserves the **alpha.7** CLI, file and terminal studies, 500 additional startup pairs per launch mode, checkout patches and rechecks, and methodology notes.

## Verify and package

Run these offline checks from the complete repository on Linux with Python 3.11 or later.

```sh
python3 -EsB scripts/site_release9.py
python3 -EsB scripts/site_cli.py
python3 -EsB scripts/site_evidence.py
python3 -B scripts/check_website.py
```

The first three audit alpha.9, alpha.8 and alpha.7 respectively. Add `--write` only to regenerate the corresponding outputs. The website check validates local links, anchors, download names and example evidence. Add `--browser` with Playwright and Chromium installed for offline chart, keyboard, responsive layout and no-script checks. Use `--chromium PATH` to choose a browser. Add `--require-downloads` to verify staged archives against `SHA256SUMS`. Local checksums do not authenticate a publisher.

Commit reviewed assets and evidence before [packaging verified builds](BUILD.md#package-verified-builds). With the distribution in `dist/alpha9`, choose fresh ZIP names.

```sh
python3 -EsB scripts/site_evidence.py --archive dist/bolt-measurements.zip
python3 -EsB scripts/package_site.py --distribution dist/alpha9 \
  --measurements dist/bolt-measurements.zip \
  --out dist/Bolt-5.0.0-alpha.9-website.zip
```

The packager compares committed assets and audited reports with the source ZIP, verifies downloads and reads back the finished archive. The local ZIP includes five platform builds, the Linux guest, source, measurements and checksums. Nothing is published.

## Artwork and optional glass

The original AI-generated coastal train artwork ships as `coast.webp` and `coast-phone.webp`. Keep the [Geist](../website/assets/geist-OFL.txt) and [Geist Mono](../website/assets/geist-mono-OFL.txt) licenses and [Liquid Glass UI notices](../website/assets/glass/NOTICE.txt) with the assets.

To preview the optional header highlight, serve only the site directory.

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory website
```

Open [localhost](http://127.0.0.1:8000/). Once the page loads, browsers with WebGL2 and ResizeObserver can add the highlight using the bundled engine. File URLs, data saver, forced colors, reduced motion and reduced transparency skip it. Navigation works independently.

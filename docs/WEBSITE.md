# Bolt website

The hosted site uses the [site builder](https://github.com/natanelia/bolt-harness/tree/site/build-tools) with `--bash` to transform the reviewed alpha.14 archive. Publish the generated site. The [installer](../install.sh) is the only app installation path on the site. Its pinned payloads live on GitHub. The Linux guest, source and raw evidence remain separate.

The hero, performance section and default benchmark charts all use the [alpha.16 comparison](../evidence/alpha16/README.md). The install command delivers that same release. The builder pins the observations, checks sample counts and recomputes all three views. Current measurements render as static HTML with keyboard-accessible radio buttons for ten chats, one chat and startup. Earlier comparisons live on a separate archive page with the original release labels.

## Archived alpha.14 packaging input

Open [index.html](../website/index.html) directly to preview the site for **Bolt 5.0.0-alpha.14**. The pages run locally without a build, account or model. They make no third-party requests. Real downloads are staged separately in `website/downloads/`. The primary button shows the selected build and architecture where detectable. Review the platform selector before downloading, especially on ARM64 systems whose browser reports an x86 platform.

The homepage presents Bolt as a terminal AI coding harness. One chat handles questions and edits. Users describe the goal, then the agent decides when to inspect a file, change it or use an approved check. The example uses a session-only Sandboxed draft across folders. The FAQ explains which operations are available under each [permission](TERMINAL_GOALS.md#project-permissions). Keep Linux guest checks distinct from commands that run directly on the host. Feature descriptions refer to the current preview. Historical results always carry their measured version.

The [Bedrock guide](../website/bedrock.html) shows the profile picker, optional hidden key, billing and first question. The menu is an illustration. Never collect AWS credentials on the website. Account selection happens inside Bolt.

## Three independent requests

[Examples](../website/index.html#demo) shows one request per project. The compact checkout example always opens its matching diff. Choose a task or use the arrow keys, Home and End to explore the other examples. The browser runs no project code. Without JavaScript the examples remain visible, the platform button links to the download section and the raw studies remain available.

- **Fix a bug** shows a checkout repair using a simulated model on Linux. The [alpha.12 record](../evidence/alpha12/offline/repair.json) ties the one-line change to the original failure, corrected $5.50 shipping charge and four passing tests. The independent checker graded the same patch.
- **Build a feature** shows a two-file catalog change. The [saved receipt](../evidence/mcp-session/catalog-patch/receipt.json) and [seven checks](../examples/catalog/acceptance.json) support the search results. Searching for “cafe” finds Café noir and Ice CAFE while inactive Café latte stays hidden.
- **Explore code** explains how a slash in a product ID changes a URL. Keep the cited line in [route.mjs](../examples/web/src/route.mjs) and both paths consistent with the [web example](../examples/web/acceptance.json). No files change.

The [bottom bar preview](../website/index.html#workflow) produces a `/statusline` command for the terminal. Select a combination of edits, patch size, time and test runner. The displayed values come from the same simulated alpha.12 checkout repair. The page does not read your terminal, use your clipboard or store settings.

The separate [checkout comparison](../website/checkout.html) uses [alpha.12 rechecks](../evidence/alpha12/pricing/README.md). Both patches passed four original tests. Two of 18 additional cases distinguished them. Edit [the template](../scripts/checkout_template.html) and regenerate the page with `site_evidence.py --write`.

## Read the benchmarks

[Study](../website/measurements.html#compare) compares Bolt, Codex, Claude Code, Antigravity and Pi. [Tool study](../website/measurements.html#lab) covers startup, six search workloads and eight excerpts from a 32 MiB file. Both selectors start on alpha.12 at `b0ab6b8`. Each offers the alpha.11, alpha.10, alpha.9, alpha.8 and alpha.7 studies independently. The alpha.12 records belong to the earlier Linux x86-64 executable. The current installer and terminal gallery use alpha.14. Each other version describes its own build. Antigravity lacked a matching offline provider for the read and edit trials. Its rows show why those values are missing. These workloads cannot predict time to a correct fix.

The hero links to [ten open chats](../website/measurements.html#open-chats). Run `taskset -c 3 python3 -B scripts/bench_open_chats.py /path/to/alpha14/bh /tmp/new-samples.txt` on Linux with CPU 3 available. After one warmup, the driver runs 100 groups of ten fresh signed-out PTYs pinned to that CPU. It records the first process from launch through prompt drawing, its PSS, and the PSS of each of the ten open processes after the last one reaches its prompt. Sum the ten values within each run before taking the 50th and 95th ordered results. [Raw observations](../website/assets/open-chats.txt) include hardware, load and binary and driver digests. These are idle controller costs. They do not establish active agent capacity or inference speed.

The historical performance section and [first prompt table](../website/measurements.html#prompt) use the same 100 default launches with warm caches on Linux x86-64. Median time was 0.76 ms and median proportional set size was 1.72 MiB. No model ran. The five-CLI screen test and peak RSS read trial use separate launches. They measure different endpoints.

The source ZIP includes records for six measured releases under `evidence/alpha12`, `evidence/alpha11`, `evidence/alpha10`, `evidence/alpha9`, `evidence/alpha8` and `evidence/alpha7`. The separate `bolt-measurements.zip` preserves the **alpha.7** CLI, file and terminal studies, 500 additional startup pairs per launch mode, checkout patches and rechecks, and methodology notes.

## Capture the terminal gallery

Use the matching Linux x86-64 executable. The script opens two real terminals in a temporary checkout, first signed out and then with a scripted offline peer. It sends a question, a Trusted edit and a Sandboxed request for a sibling folder. Both files on disk must match their expected contents. A verified claim, stale citation, direct save in the sandbox or cropped terminal line stops capture. The example uses an exclusive new directory at `/tmp/bolt-shop` so the displayed path is reproducible. If this name is in use, capture stops before writing to it.

```sh
shots=$(mktemp -d)
python3 -EsB scripts/render_chat.py "$BH" --columns 80 --out "$shots/desktop"
python3 -EsB scripts/render_chat.py "$BH" --columns 52 --out "$shots/phone"
python3 -EsB scripts/render_access.py "$BH" --columns 80 --out "$shots/access-desktop"
python3 -EsB scripts/render_access.py "$BH" --columns 52 --out "$shots/access-narrow"
```

Inspect the SVGs and compare the two capture receipts. Stage all four SVGs and the matching capture.json for each width in the respective `website/assets/terminal/` directory. Keep each permission walkthrough under `evidence/alpha14/access/` and copy its three SVGs to `website/assets/access/` with the appropriate width prefix. Use `--capture-binary "$BH"` with the website check to bind the screenshots to the release.

## Verify and package

Run these offline checks from the complete repository on Linux with Python 3.11 or later.

```sh
python3 -EsB scripts/site_preview.py
python3 -EsB scripts/site_release9.py
python3 -EsB scripts/site_cli.py
python3 -EsB scripts/site_evidence.py
python3 -B scripts/check_website.py
```

The first command checks alpha.12, alpha.11 and alpha.10 against their individual build records. It generates the three charts and verifies that each prompt table uses the correct executable. The next three check alpha.9, alpha.8 and alpha.7 respectively. Earlier releases used a different chat prompt. The auditor validates each driver digest, then uses the historical prompt in a private module for those three data files only. Add `--write` to a site generator only when regenerating its outputs. Test the protocol and release separation from `scripts/` with `python3 -B -m unittest test_package_site test_site_cli test_site_release9 test_site_preview`.

The website check validates local links, anchors, download names and example evidence. Each status bar sample comes from the checkout receipt. Every file chart counts wins by joining raw records on trial number, excluding the warm-up. It checks the default and optional searches separately. With Playwright and Chromium installed, add `--browser` for offline charts, bottom bar interaction, keyboard navigation, forced colors, seven simulated platform hints, 19 responsive layouts and the no-script fallback. Use `--chromium PATH` to choose a browser. Add `--require-downloads` to verify staged archives against `SHA256SUMS`. Local checksums do not authenticate a publisher.

Commit reviewed assets and evidence before [packaging verified builds](BUILD.md#package-verified-builds). After [building the compact app downloads](BUILD.md#compact-app-downloads) in `dist/alpha14/apps`, [build the Mac installer](MAC_INSTALLER.md#offline-rebuild) and verify its receipt in `evidence/alpha14/downloads/installer.json`. Choose fresh ZIP names.

```sh
python3 -EsB scripts/site_evidence.py --archive dist/bolt-measurements.zip
python3 -EsB scripts/package_site.py --distribution dist/alpha14 --apps dist/alpha14/apps \
  --mac-installer dist/alpha14/installer/Bolt-5.0.0-alpha.14-macos-universal.pkg \
  --measurements dist/bolt-measurements.zip \
  --out dist/Bolt-5.0.0-alpha.14-website.zip
```

The packager compares committed assets and audited reports with the source ZIP, verifies downloads and reads back the finished archive. The local ZIP includes five compact platform apps, the Mac installer, the Linux guest, source, measurements and checksums. Nothing is published.

## Artwork and navigation

The red Bolt train emerges from an orbital railway onto a prehistoric coastline. The two original AI-generated compositions ship as `coast.webp` and `coast-phone.webp`. Keep the [Geist](../website/assets/geist-OFL.txt) and [Geist Mono](../website/assets/geist-mono-OFL.txt) licenses with the assets.

The header uses [CSS glass](../website/glass.css) from first paint. Check the links over the sky, dark examples and light sections. Forced colors, reduced transparency and browsers without backdrop filters get a solid surface.

The whole hero uses an off-axis perspective camera. Each of the two original paintings is projected onto a fitted scene with carriage sections, a rounded cab, stone arches, hills, a recessed portal and near grass. Moving the pointer across the hero changes the viewpoint. A tap takes a brief look into the scene. The headline and controls stay in place. The camera has a limited travel range because the paintings show only one view.

The poster is the entire first paint. Interaction allocates one WebGL draw surface or a bounded software renderer of the same geometry. The renderer stops on a still pointer and releases resources when hidden or offscreen. Reduced motion and forced colors keep the poster. There is no animation library, image service or extra texture download.

Run `node --test scripts/test_journey.mjs` for the neutral pose, edge coverage, depth ordering and input handling. Run `python3 scripts/check_website.py --journey` for the offline Chromium suite. Add `--captures /tmp/bolt-poses` to inspect both renderers at desktop, tablet and phone sizes.

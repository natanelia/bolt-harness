# Agent Skills

Select a reviewed `SKILL.md` when a task needs a particular way of working. The selected name, description and Markdown provide advice for that task. A skill cannot grant access to files, change the selected account, authorize tools or waive a check.

## Try a review skill

The [checkout review skill](../integrations/addons/review-pricing/SKILL.md) is included in the download. Preview it from the extracted package with `./nymcode skills --base examples/checkout --skill integrations/addons/review-pricing/SKILL.md`. In Windows PowerShell, use `.\nymcode.exe` for the executable.

To adapt it for another project, save this example as `/absolute/outside/review-pricing/SKILL.md` in a private directory outside the project. Replace the example paths with your own.

```markdown
---
name: review-pricing
description: >-
  Trace how the checkout calculates totals.
  Use this when reviewing changes to discounts and shipping.
metadata:
  version: "1.0"
---

Read the approved calculation. Identify which amount each discount applies to.
Cite the line that determines the total and mention any missing inputs.
```

Preview the selection offline before using a provider. The preview reports names, digests and sizes. Read the original instructions yourself before including them.

```sh
nymcode skills --base project --skill /absolute/outside/review-pricing/SKILL.md
```

Use the skill with an explicitly selected input. This task can send the guidance and approved source to the selected provider. Normal account limits and charges apply.

```sh
nymcode ask "How is the total calculated?" --base project --read code.py \
  --skill /absolute/outside/review-pricing/SKILL.md
```

`nymcode ask`, `nymcode fix`, `nymcode run` and `nymcode chat` accept `--skill`. In chat, use `/skill PATH` to select one, `/skills` to review the current selection and `/skills clear` to remove the skills. `/clear` also clears the selection. A managed policy can withhold the `skills` right.

## How much advice the model sees

A small selection of up to 2 KiB in total travels with the question. For larger selections, a provider first sees each skill’s name, description and an identifier such as `skill-1`. It can request the body of a relevant skill with `discover`. Include the exact name as a separate word, for example “Use $review-pricing to check the voucher”, to send that body on the first decision. This works only for skills you have already selected. Select only documents you are comfortable sharing in full with that provider.

The 2 KiB threshold is a starting point. Loading guidance later can cost another model decision. An attached session still receives its full explicit selection once. NymCode rechecks the selected documents on each operation and stops on a change. The identifier has no meaning outside the current selection.

## Supported file format

Use UTF-8 with LF or CRLF line endings. Start the file with a line containing only `---`. End the front matter with a second such line. Follow it with nonempty Markdown. The Markdown keeps its original indentation and line endings. Including a link to another file or script does not load it or run it.

- A selection can include up to four distinct skill names and 24 KiB of raw files combined. Each file is limited to 16 KiB, including at most 4 KiB of front matter between the delimiters.
- Set `name` to 1–64 lowercase ASCII letters, digits and single internal hyphens. Match the parent directory name for compatibility with other Agent Skills clients. NymCode checks the file name `SKILL.md` and accepts other parent directory names.
- Give `description` 1–1,024 characters. Plain wrapped lines and `>` or `>-` fold adjacent lines into a sentence. `|` and `|-` keep internal line breaks. Use one consistent indentation level with spaces. Trailing block line breaks are dropped.
- For a scalar containing a colon followed by a space or an inline comment marker, use single quotes with doubled apostrophes or double quotes with JSON escapes. Keep quoted values on one line.
- Optional `license` and `compatibility` are single-line values. Compatibility takes at most 500 characters. `metadata` accepts a flat mapping of simple keys to single-line values. These annotations are screened and discarded.

NymCode supports a limited subset of [Agent Skills front matter](https://agentskills.io/specification). It rejects repeated or unknown top-level keys, `allowed-tools`, hooks, YAML tags, anchors and aliases. It never searches for other skills automatically.

Treat skill text as untrusted. A misleading instruction can still influence a model. Review what the skill asks for, and keep secret or unrelated content out of the file. Screening can withhold suspected credentials and unsafe display characters, but it cannot guarantee confidentiality.

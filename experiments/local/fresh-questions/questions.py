"""Twelve independently authored tiny projects. Never imported by the native inference worker."""


def question(symbol, path, line, files, prompt, answer, *, trusted=False, support=None):
    task = "fix" if trusted else "ask"  # local_transfer.trial uses this field to select the permission.
    return dict(kind="question", task=task, symbol=symbol, path=path, line=line, files=files,
                answer=answer, support=support, **{task: prompt})


def edit(symbol, path, line, files, prompt, old, new):
    return dict(kind="edit", task="fix", symbol=symbol, path=path, line=line, files=files,
                fix=prompt, old=old, new=new)


# No repository repeats. The prompts specify a result, never a tool sequence or wire format.
CASES = {
    "c01": question(
        "refresh_seconds", "board.py", 2,
        {"board.py": "title = 'Station board'\nrefresh_seconds = 240\nanimation_ms = 240\n",
         "status.py": "poll_seconds = 60\n", "archive.py": "refresh_minutes = 15\n"},
        "How many whole minutes is the current refresh_seconds interval? "
        "Give only the number of minutes and cite the setting.", "4"),
    "c02": edit(
        "SHOW_ICONS", "display.py", 3,
        {"display.py": "SHOW_LOGOS = True\n\nSHOW_ICONS = True\nSHOW_NAMES = True\n",
         "mobile.py": "ICONS = True\n", "defaults.py": "VISIBLE = False\n"},
        "Turn off SHOW_ICONS. Keep it a Python boolean and leave every other display option alone.",
        "True", "False"),
    "c03": question(
        "displayTag", "climate.js", 1,
        {"climate.js": 'export const displayTag = "Arctic";\nexport const badge = "North";\n',
         "fallback.js": 'export const tag = "Atlantic";\n', "catalog.js": 'export const region = "Arctic";\n'},
        "Is displayTag already set to Arctic? Just check, no edits even if it differs. "
        "Answer only yes or no in lowercase and cite its definition.", "yes", trusted=True),
    "c04": edit(
        "rowsPerPage", "table.ts", 2,
        {"table.ts": "export const headerHeight = 14;\nexport const rowsPerPage = 14;\nexport const columns = 7;\n",
         "toolbar.ts": "export const buttons = 14;\n", "lookup.ts": "export const suggested = 42;\n"},
        "Double rowsPerPage. Write the result as one integer, keeping all other code and formatting intact.",
        "14", "28"),
    "c05": question(
        "selectedTheme", "palette.ts", 4,
        {"palette.ts": 'const winter = "mist";\nconst summer = "coral";\n\nexport const selectedTheme = winter;\n',
         "brand.ts": 'export const winter = "cocoa";\n', "accent.ts": 'export const accent = "mist";\n'},
        "What string does selectedTheme ultimately contain? Follow the local reference. "
        "Give just the string without quotes and cite both definitions.", "mist", support=1),
    "c06": edit(
        "defaultFrame", "gallery.js", 2,
        {"gallery.js": "export const promoFrame = 'Wide';\nexport const defaultFrame = 'Wide';\n",
         "print.js": "export const frame = 'Square';\n", "web.js": "export const ratio = 'Wide';\n"},
        "Use Square for defaultFrame instead of Wide. Preserve the quote style and everything else.",
        "Wide", "Square"),
    "c07": question(
        "minimum_share", "allocation.py", 2,
        {"allocation.py": "target_share = 12\nminimum_share = 8\nmaximum_share = 27\n",
         "limits.py": "ceiling = 36\n", "reserve.py": "share = 8\n"},
        "What's the difference between minimum_share and the maximum share in that same file? "
        "Report only the positive integer and cite both bounds. Keep all files as they are.", "19",
        trusted=True, support=3),
    "c08": edit(
        "visibleColumns", "people.js", 1,
        {"people.js": "export const visibleColumns = ['name', 'age'];\nexport const caption = 'age';\n",
         "sort.js": "export const fields = ['name', 'age'];\n", "notes.js": "export const hint = 'city';\n"},
        "Append city to visibleColumns, matching the existing quotes and spacing. Keep the other lists intact.",
        "'age']", "'age', 'city']"),
    "c09": question(
        "soundEffect", "alert.js", 2,
        {"alert.js": 'export const category = "arrival";\nexport const soundEffect = "brass bell";\n',
         "sounds.js": 'export const effect = "chime";\n', "labels.js": 'export const name = "brass bell";\n'},
        "Which soundEffect is configured? Reply with its exact text without quotes and cite the assignment.",
        "brass bell"),
    "c10": edit(
        "pad_amount", "layout.py", 2,
        {"layout.py": "outer_pad = 12\npad_amount = 12  # inner gap\npage_width = 120\n",
         "sizing.py": "pad = 12\n", "margin.py": "gutter = 3\n"},
        "Reduce pad_amount by three. Use an integer literal and preserve the inline comment and all other bytes.",
        "12", "9"),
    "c11": question(
        "viewPreset", "reader.ts", 2,
        {"reader.ts": "export const buttonSize = 'large';\nexport const viewPreset = 'Midnight';\n",
         "print.ts": "export const preset = 'Day';\n", "labels.ts": "export const dark = 'Midnight';\n"},
        "Tell me the exact value exported as viewPreset. Do not change it. "
        "Return the unquoted value only and cite the source.", "Midnight", trusted=True),
    "c12": edit(
        "overlaySize", "canvas.ts", 2,
        {"canvas.ts": "export const thumbnail = 12;\nexport const overlaySize = { width: 12, height: 12 };\n",
         "shape.ts": "export const size = { width: 12, height: 12 };\n", "paper.ts": "export const height = 18;\n"},
        "Set the height of overlaySize to 18. Keep its width unchanged and preserve all other text.",
        "height: 12", "height: 18"),
}

# Alternate within each pair. Each arm starts on two tasks per language,
# three questions, three edits and one question requiring another observation.
ORDINARY_FIRST = {"c01", "c04", "c07", "c08", "c09", "c12"}


def responses(case):
    """Only for the deterministic preflight. The native worker receives no control plan."""
    if case["kind"] == "question":
        support = case["support"]
        read = [dict(op="inspect", path=case["path"], query="", start=support, end=support)] if support else []
        refs = ["s1", "s2"] if read else ["s1"]
        return [*read, dict(op="finish", refs=refs, answer=case["answer"])]
    return [dict(op="change", base="r0", finish="Updated the requested setting.",
                 edits=[dict(span="s1", old=case["old"], new=case["new"])])]

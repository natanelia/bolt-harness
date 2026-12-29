#!/usr/bin/env python3
"""Check the slash menu against Rust help and dispatch without building NymCode."""
import argparse
from pathlib import Path
import re

SHORTCUTS = {"help", "doctor", "quit", "explain"}
PRIORITY = ["login", "help", "fix", "review", "clear"]
QUOTED = r'"([a-z][a-z-]*)"'
ARM = re.compile(r'(?m)^([ \t]+)("[a-z-]+"(?:\s*\|\s*"[a-z-]+")*)(?:\s+if [^\n]*?)?\s*=>')


def require(test, message):
    if not test:
        raise ValueError(message)


def arms(block):
    """Ignore nested matches on arguments such as on, off or guided."""
    found = list(ARM.finditer(block))
    require(found, "Cannot identify Rust dispatch arms")
    first = min(len(m[1]) for m in found)
    return {word for m in found if len(m[1]) == first for word in re.findall(QUOTED, m[2])}


def compare(source, expected, actual):
    require(expected == actual,
            f"{source} differs. Missing {sorted(expected-actual)}, extra {sorted(actual-expected)}")


def check(chat, palette):
    guide = chat.split("const GUIDE: &str =", 1)[1].split('";', 1)[0]
    documented = set(re.findall(r'(?<!\S)/(\S+)', guide))
    parser = chat.split("fn parse(&mut self, op:", 1)[1].split("Ok(Action::Command(", 1)[0]
    early, dispatch = parser.split("let command = match op {", 1)
    shortcuts = chat.split("let (op, arg) = split(&line);", 1)[1].split("let goal =", 1)[0]
    handlers = arms(dispatch) | arms(shortcuts)
    handlers.update(re.findall(r'if op == ' + QUOTED, early))
    for names in re.findall(r'arg\.is_empty\(\)\s*&&\s*matches!\(\s*op,\s*([^)]+)\)', early):
        handlers.update(re.findall(QUOTED, names))
    compare("GUIDE plus shortcuts", handlers, documented | SHORTCUTS)

    table = palette.split('static COMMANDS:', 1)[1].split('= &[', 1)[1].split('];', 1)[0]
    rows = re.findall(r'\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,?\s*\)', table)
    require(len(rows) == table.count('("') + table.count('(\n'), "Unrecognized command row")
    names = [name for name, _ in rows]
    require(names[:5] == PRIORITY, "Unexpected menu order")
    require(len(set(names)) == len(names), "Duplicate command name")
    for name, hint in rows:
        require(len(name) <= 12 and re.fullmatch(r"[a-z]+(?:-[a-z]+)*", name),
                f"Invalid command name {name!r}")
        require(1 <= len(hint) <= 40 and hint == hint.strip() and hint.isascii() and hint.isprintable(),
                f"Invalid description for /{name}")
    compare("Palette", handlers, set(names))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat", type=Path, default=Path("src/chat.rs"))
    parser.add_argument("--palette", type=Path)
    parser.add_argument("--list", action="store_true", help="Show commands in menu order")
    args = parser.parse_args()
    palette = args.palette or args.chat.with_suffix("") / "palette.rs"
    try:
        rows = check(args.chat.read_text(encoding="utf-8"), palette.read_text(encoding="utf-8"))
    except (ValueError, IndexError, OSError) as exc:
        parser.error(f"Check the menu, help and dispatch source. {exc}")
    if args.list:
        for name, hint in rows:
            print(f"/{name:<12} {hint}")
    else:
        print(f"Verified {len(rows)} commands against chat dispatch and help.")


if __name__ == "__main__":
    main()

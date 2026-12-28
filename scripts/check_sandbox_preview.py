#!/usr/bin/env python3
"""Exercise the exact local disk preview, private draft, and permission boundary in one terminal."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
import check_sandbox_refs as refs
from check_sandbox import START, authorize, lines, records, require, terminal


def verify(binary, root, env, _guest):
    sibling = root/"other/tax.py"
    sibling.write_text(refs.SOURCE)
    (root/"delivered").touch()
    (root/"project/tax.py").write_text("RATE = 9000\n")
    large = root/"other/large.ts"
    large.write_text("NO_PARTIAL\n"+"x"*6400+"\n"+"y"*6500+"\n")
    linked = root/"third/link.py"
    linked.symlink_to(sibling)
    count = 0

    def view(path, expected=(), absent=()):
        nonlocal count
        before = records(root)
        known = set((root/"state").glob("*.bolt"))
        response = chat.step(b"\x15/view "+path.encode()+b"\r", START).rpartition(START)[0]
        body = "\n".join(lines(response))
        require(all(word in body for word in expected)
                and not any(word in body for word in (*absent, "RATE = 9000", "NO_PARTIAL")),
                (path, body[-280:]))
        require(records(root) == before and known == set((root/"state").glob("*.bolt")),
                "A local preview sent a request or created a task")
        count += 1

    rate = ("RATE = 40",)
    other = ("keep-this-line-local", "OTHER = 7", "Preview shortened")
    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        for spec in ("../other/tax.py:2", "@../other/tax.py:2-2", f"{sibling}:2", "~/other/tax.py:2"):
            view(spec, rate, other)
        view("../other/tax.py:2-3", (*rate, "OTHER = 7"), ("keep-this-line-local",))
        view("../Cart Library/fees.mjs:1", ("fee = 550",))
        view('@"../Cart Library/fees.mjs":1', ("fee = 550",))
        view("../other", ("tax.py",), rate)
        for bad in ("../other/tax.py:2-8", "../other/tax.py:02", "../other/tax.py:0",
                    "../other/tax.py:3-2", "../other/tax.py:1-201", "@../other/tax.py:1 @./total.py",
                    '"../other/tax.py:2"', "../third/link.py:2", "../other/.env:1", "../other:1",
                    "../other/large.ts:1-3"):
            view(bad, (), (*rate, *other, "from folder1", "fee = 550", "RATE = 42"))
        require(not records(root), "Model called before first goal")
        chat.prompt(refs.DRAFT, None, "Private rate changed.")
        view("@../other/tax.py:2", (*rate, "On disk", "/review"), (*other, "RATE = 42"))
        chat.prompt(refs.FOLLOW, None, "Private value is 42.")
        authorize(chat, "r")
        view("../other/tax.py:2", (), rate)
        view("@../other/tax.py:2", (), rate)
        authorize(chat, "s")
        view("../other/tax.py:2", rate, other)
        chat.prompt(refs.DISK, None, "Disk value is 40.")
    require(sibling.read_text() == refs.SOURCE and linked.is_symlink()
            and len(records(root)) == 4 and len({r["key"] for r in records(root)}) == 1,
            "Unexpected write, decision or changed routing key")
    return dict(previews=count, grants=3, decisions=4, host_changes=False)


if __name__ == "__main__":
    case.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        refs.case_decide = case.decide
        case.decide = refs.decide
        case.fixture(Path(sys.argv[2]))
    else:
        print(json.dumps(case.run(Path(sys.argv[1]).resolve(strict=True), False, check=verify), indent=2))

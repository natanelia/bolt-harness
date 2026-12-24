#!/usr/bin/env python3
"""Test ordinary Git consumption of the two inert patches in disposable repositories."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

from compare import require, sha, terminal, tree


def run_case(binary, git, root, name, newline, ending):
    home = root / "isolated-home"
    project = root / "repo"
    folder = project / "src"
    home.mkdir(parents=True)
    folder.mkdir(parents=True)
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if key in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_CEILING_DIRECTORIES=str(root),
               PATH=str(git.parent), LC_ALL="C")

    def command(*args, body=b""):
        return subprocess.run(args, cwd=project, env=env, capture_output=True, input=body, timeout=20, check=True)

    def cli(*args, body=b""):
        return terminal(command(binary, "--state", root/"private", "--json", *args, body=body).stdout)[-1]

    def vcs(*args):
        return command(git, "-c", "core.autocrlf=false", *args)

    vcs("init", "--quiet", "--template=")
    path, target = folder/"colors.ts", folder/"addition.ts"
    path.write_bytes(b"// previous stage\n")
    vcs("add", "--", "src/colors.ts")
    # Preserve a staged version that differs from the authorized working bytes.
    original = newline.join(["// working π".encode(), b"export const saved = 42;",
                             b"export const caption = 'Grey';"]) + ending
    inserted = b"export const addition = 12;" + ending
    path.write_bytes(original)
    untouched = tree(project/".git")
    contract = root/"acceptance.json"
    contract.write_text(json.dumps(dict(kind="text", cases=[
        dict(name="remove old", path="src/colors.ts", literal="Grey", before=1, after=0),
        dict(name="new caption", path="src/colors.ts", literal="Gray", before=0, after=1),
        dict(name="preserved", path="src/colors.ts", literal="saved = 42", before=1, after=1),
        dict(name="new file", path="src/addition.ts", literal="const addition =", before=0, after=1)
    ])))
    actions = [
        dict(op="inspect", path="src/colors.ts"), dict(op="inspect", path="src/addition.ts"),
        dict(op="change", base="r0", edits=[
            dict(span="s1", old="Grey", new="Gray"), dict(span="s2", old="", new=inserted.decode())])
    ]
    events = b"".join(json.dumps(row).encode()+b"\n" for row in actions)
    selected = cli("fix", "Correct the caption and add the declared module", "--provider", "session",
                   "--scope", "src", "--create", "src/addition.ts", "--contract", contract, body=events)
    require(selected["status"]=="verified", "The synthetic contract did not pass")
    task = selected["task"]
    pair, undo = root/"pair", root/"undo"
    out = cli("export", task, "--out", pair, "--with-undo")["result"]
    require(out["undo_bytes"] > 0 and not out["host_changes"] and (pair/"COMPLETE").is_file(),
            "Missing forward or inverse evidence")
    require(path.read_bytes()==original and not target.exists(), "The harness installed a private change")
    for check in (["--check"], []):
        vcs("apply", "--whitespace=nowarn", *check, pair/"change.patch")
    require(path.read_bytes()==original.replace(b"Grey",b"Gray") and target.read_bytes()==inserted,
            "Git installed different postimages")
    current = tree(folder)
    proposal = cli("undo", task, "--out", undo)["result"]
    require(not proposal["verified"] and not proposal["host_changes"] and tree(folder)==current,
            "The inverse modified host files or overstated verification")
    for artifact in ("candidate.json", "undo.patch"):
        require((pair/artifact).read_bytes() == (undo/artifact).read_bytes(), "The observed postimage differs")
    for check in (["--check"], []):
        vcs("apply", "--whitespace=nowarn", *check, undo/"undo.patch")
    require(path.read_bytes()==original and not target.exists(), "The inverse failed to restore the working view")
    require(untouched==tree(project/".git"), "Git index or refs changed")
    return dict(case=name, change=sha(pair/"change.patch"), undo=sha(undo/"undo.patch"),
                working_bytes_restored=True, index_and_refs_preserved=True, host_write_by_bolt=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args=parser.parse_args()
    binary=args.binary.resolve(strict=True)
    git=Path(shutil.which("git")).resolve(strict=True)
    cases=[("lf",b"\n",b"\n"),("crlf",b"\r\n",b"\r\n"),("missing_final",b"\n",b"")]
    # Git creates test files with mode 0644. The parent is owner-only.
    old_mask=os.umask(0o022)
    try:
        with tempfile.TemporaryDirectory(prefix="bh-undo-") as folder:
            results=[run_case(binary,git,Path(folder)/name,name,start,end) for name,start,end in cases]
    finally:
        os.umask(old_mask)
    report=dict(schema="bolt.git-undo/1", binary=sha(binary), script=sha(Path(__file__)),
                platform=platform.platform(), git=subprocess.check_output([git,"--version"],text=True).strip(),
                inference=False, disposable_only=True, cases=results)
    with args.out.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    print(f"Git forward and inverse application restored all {len(results)} dirty worktrees and staged indexes")


if __name__=="__main__":
    main()

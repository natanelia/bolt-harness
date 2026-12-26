#!/usr/bin/env python3
"""Run from Bolt's root with the pinned formal dependencies."""
import argparse
import json
from pathlib import Path
import runpy
import sys

sys.path.insert(0, str(Path("formal").resolve(strict=True)))
from check import engines, require, run, sha

MODEL = Path(__file__).resolve().with_name("PackPreview.tla")
CFG = MODEL.with_suffix(".cfg")
LOCAL = '{"none","search","read","checks","workspace"}'

MUTATIONS = {
    "runtime_only": ("safe == op \\in " + LOCAL, "safe == TRUE", "Whole"),
    "allow_mcp": (LOCAL, LOCAL[:-1] + ',"mcp"}', "Whole"),
    "allow_recursion": (LOCAL, LOCAL[:-1] + ',"extension"}', "Whole"),
    "grep_text": ('"literal"  -> <<"none","none">>', '"literal"  -> <<f.name,"none">>', "Whole"),
    "skip_false": ('"dead"     -> <<f.name,"none">>', '"dead"     -> <<"none","none">>', "Whole"),
    "skip_operand": ('"lazy"     -> <<f.name,"none">>', '"lazy"     -> <<"none","none">>', "Whole"),
    "outer_only": ('<<f.name,"search">>', '<<"search","none">>', "Whole"),
    "first_call_only": ('IF p.slot = 1', 'IF FALSE', "Whole"),
    "first_tool_only": ('IF p.tool = 1', 'IF FALSE', "Whole"),
    "early_catalog": ('!.tool = 2, !.slot = 1', '!.tool = 2, !.slot = 1, !.listed = 1', "NoPrefix"),
    "wrong_tool": ('!.denied = p.tool', '!.denied = 1', "Located"),
    "wrong_method": ('!.cause = op', '!.cause = "mcp"', "Cause"),
}

# Each probe names a complete ordered pack, the expected location (zero
# for acceptance) and the expected opcode. These agree with preview.py.
PROBES = {
    "LiteralOnly": ("literal","mcp", "literal","extension", 0,"none"),
    "RetainLocal": ("argument","workspace", "tail","workspace", 0,"none"),
    "LateDeadArm": ("direct","workspace", "dead","mcp", 2,"mcp"),
    "SkippedRecursion": ("literal","extension", "lazy","extension", 2,"extension"),
    "InnerCall": ("argument","mcp", "direct","workspace", 1,"mcp"),
    "FirstFailure": ("tail","extension", "argument","mcp", 1,"extension"),
}


def variants(source):
    for label, (before, after, rule) in MUTATIONS.items():
        require(source.count(before) == 1, f"Bad mutation site {label}")
        yield "mutations", label, source.replace(before, after), rule
    for label, (a,x,b,y,index,op) in PROBES.items():
        rule = "Unreachable" + label
        probe = (f'{rule} == ~(p.pc = "done" /\\ p.listed = {2 if index == 0 else 0} '
                 f'/\\ p.denied = {index} /\\ p.cause = "{op}" '
                 f'/\\ p.pack = <<Form("{a}","{x}"),Form("{b}","{y}")>>)')
        text = source.rstrip().rstrip("=").rstrip() + "\n" + probe + "\n====\n"
        yield "witnesses", label, text, rule


def match_examples():
    data = runpy.run_path(str(MODEL.with_name("preview.py")))
    rows = list(data["packs"]())
    corpus = {label: expected for label, _, expected in rows}
    require(len(corpus) == len({data["encode"](p) for _,p,_ in rows}) == len(rows) == 340,
            "Expected distinct CLI inputs and labels")
    for label, (a,x,b,y,index,op) in PROBES.items():
        require(corpus[".".join((a,x,b,y))] == (index, op), f"Changed CLI witness {label}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Run pinned TLC instead of tla-ts.")
    parser.add_argument("--model-only", action="store_true", help="Skip mutants and reachability probes.")
    parser.add_argument("--static", action="store_true", help="Only check edits and CLI examples. No engine.")
    args = parser.parse_args()
    source = MODEL.read_text(encoding="utf-8")
    config = CFG.read_text(encoding="utf-8")
    match_examples()
    if args.static:
        tests = list(variants(source))
        require(len({t[2] for t in tests}) == len(tests), "Duplicate variant")
        print("Mutation sites and CLI examples agree. Model engines were skipped.")
        return
    engine, cmd, version = list(engines(args.tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    states = run(cmd, MODEL.stem, source, config)
    # Choose 18 x 18 packs. 10 first slots and eight complete forms pass.
    # Scan populations are 324, 180, 144 and 80. All 324 packs terminate.
    distinct = 1 + 18*18 + 10*18 + 8*18 + 8*10 + 18*18
    require(states == (distinct + 18*18, distinct, 6), f"Unexpected state counts {states}")
    result = dict(engine=engine, version=version, generated=states[0], distinct=states[1],
                  depth=states[2], model=sha(MODEL), config=sha(CFG), mutations={}, witnesses={})
    if not args.model_only:
        for group, label, text, name in variants(source):
            cfg = f"SPECIFICATION Spec\nINVARIANT {name}\n"
            result[group][label] = run(cmd, MODEL.stem, text, cfg, name)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

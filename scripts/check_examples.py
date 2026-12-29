#!/usr/bin/env python3
"""Regrade the exact measured revisions with frozen examples, outside the timing trial."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from check_evidence import digest, require
from compare import ARMS, CASES, ROOT, sha, terminal, tree

SIZES = {"agent":5, "javascript":5, "typescript":7}


def json_digest(domain, value):
    return digest(domain, json.dumps(value, ensure_ascii=False, separators=(",",":")).encode())


def expected(path, checker):
    """Build the expected contract and complete typed observations without importing project code."""
    raw = path.read_bytes()
    data = json.loads(raw)
    # Map keys inside a serde_json::Value are ordered. The fields of the
    # surrounding records follow their typed Rust representation instead.
    values = json.loads(json.dumps(data["cases"], sort_keys=True))
    cases = [dict(name=c["name"],args=c["args"],before=c["before"],after=c["after"]) for c in values]
    plan = dict(kind="function", entry=data["entry"], function=data["function"], cases=cases)
    require(plan == data and len({c["name"] for c in cases}) == len(cases), "Unexpected example contract")
    identity = digest("bolt.contract-file/1", raw)
    contract = json_digest("bolt.contract/1", [identity,checker,plan])
    observations = {}
    for phase in ("before","after"):
        rows = [dict(id=i,kind="return",value=c[phase],after=c["args"]) for i,c in enumerate(cases)]
        observations[phase] = json_digest("bolt.observations/1",dict(error=None,line=None,rows=rows))
    return contract, observations, len(cases)


def target(data):
    patches = {(r["base"],r["revision"],r["patch"]) for r in data[3:-1] if r["status"]=="verified"}
    require(len(patches)==1, "Expected one delivery across measured successes")
    return next(iter(patches))


def verify(name, arm, receipt, support, data):
    base, revision, patch = target(data)
    checker = support["checkers"][arm]
    contract, hashes, count = expected(ROOT/"examples"/CASES[name][0]/"acceptance.json", checker)
    require(receipt["checker"]==checker and receipt["runner"]==support["runners"][arm]
            and receipt["provider"]=="none" and receipt["contract"]==contract!=support["suites"][name][arm]
            and (receipt["base"],receipt["candidate"],receipt["patch_digest"])==(base,revision,patch)
            and receipt["status"]=="verified" and not receipt["host_changes"] and not receipt["unresolved_effects"]
            and receipt["usage"]["decisions"]==receipt["usage"]["codex_invocations"]==0
            and receipt["usage"]["guest_attempts"]==receipt["usage"]["checks"]==2
            and receipt["task"] not in {r["task"] for r in data[1:-1]},
            "Different candidate, authority or runner in example check")
    for phase in ("before","after"):
        grade = receipt[phase]
        require(grade["total"]==grade["passed"]==count==SIZES[name] and not grade["skips"]
                and grade["contract"]==contract and grade["revision"]==(base if phase=="before" else revision)
                and not grade["failures"] and grade["observed_digest"]==hashes[phase]
                and grade["example"]["arguments_unchanged"],"Unexpected outputs or argument mutation")


def check_one(binary, arm, name, output, support, data):
    project, scope, test, patch, _ = CASES[name]
    base = ROOT/"examples"/project
    inputs = tree(base)
    selection = (["--file","shop/pricing.py","--read","shop/shipping.py"]
                 if name=="agent" else ["--scope",scope])
    patch_file = ROOT/"evidence"/patch/"change.patch"
    require(sha(binary)==support["binaries"][arm] and sha(patch_file)==data[0]["patch_sha256"],
            "Wrong build or patch")
    with tempfile.TemporaryDirectory(prefix="nymcode-examples-") as tmp:
        state = Path(tmp)/"state"
        command = [binary,"--state",state,"--json","check","--base",base,*selection,"--read",test,
                   "--contract",base/"acceptance.json","--patch",patch_file,
                   "--expected-revision",target(data)[1],"--timeout","180"]
        try:
            p = subprocess.run(command,stdin=subprocess.DEVNULL,capture_output=True,timeout=240)
            with (output/f"{name}-{arm}.jsonl").open("xb") as out:
                out.write(p.stdout)
            end = terminal(p.stdout)[-1]
            require(end["exit"]==p.returncode==0 and tree(base)==inputs,"Check failed or checkout changed")
            verify(name,arm,end["receipt"],support,data)
            print(name,arm,end["status"],SIZES[name],"cases",flush=True)
        except BaseException:
            if state.exists():
                hold = Path(tempfile.mkdtemp(prefix="nymcode-investigate-",dir=state.parent.parent))/"state"
                state.rename(hold)
                print(f"Private state preserved at {hold}",flush=True)
            raise


def main():
    from check_performance import DIR, audit_pairs, audit_support, read
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control",type=Path)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--out",type=Path,required=True,help="New folder for all six receipts")
    args = parser.parse_args()
    support = audit_support()
    pairs = {name:read(DIR/f"{name}.jsonl") for name in SIZES}
    for name,data in pairs.items():
        audit_pairs(name,data,support)
    binaries = {k:getattr(args,k).resolve(strict=True) for k in ARMS}
    require({k:sha(p) for k,p in binaries.items()}==support["binaries"],"Use the measured binaries")
    args.out.mkdir(mode=0o700,exist_ok=False)
    for name,data in pairs.items():
        for arm,binary in binaries.items():
            check_one(binary,arm,name,args.out,support,data)


if __name__=="__main__":
    main()

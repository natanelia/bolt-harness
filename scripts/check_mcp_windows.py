#!/usr/bin/env python3
"""Check Windows MCP client denials in NymCode's offline Wine carriers.

Use a trusted cross-build capture and a fresh output
file. No external MCP server, provider, credentials, host mounts or network.
"""
import argparse
import io
import json
from pathlib import Path
import subprocess
import tarfile

from compat import IMAGES, ROOT, TARGETS, WINE, engine_args, inspect_native, require, sha


HOSTS = {"windows-x86_64": "windows-x86_64", "windows-arm64": "windows-aarch64"}
UNAVAILABLE = "The MCP socketpair channel is unavailable on this platform."
UNSELECTED = "An inherited MCP connection needs mcp-probe or an explicit --mcp-server profile."
SCRIPT = (WINE + r"""
unset NYMCODE_MCP_FD
mkdir checkout
printf '%s\n' 'export const label = "Grey";' > original
cp original checkout/view.ts
cp handbook.json selected.json
run_case() {
  expected=$1
  label=$2
  shift 2
  code=0
  nymcode --bare --state unused-state --json "$@" </dev/null >"$label.jsonl" || code=$?
  test "$code" = "$expected" || { echo "Unexpected status for $label"; exit 1; }
  test ! -e unused-state
  cmp original checkout/view.ts
  cmp handbook.json selected.json
}
run_case 0 host doctor
run_case 0 preview addons --base checkout --mcp-server selected.json
run_case 2 probe mcp-probe --base checkout --mcp-server selected.json
run_case 2 selected ask 'Find label' --provider session --base checkout --read view.ts --mcp-server selected.json
# Supply a number only. This is never a grant or an actual pipe.
export NYMCODE_MCP_FD=3
run_case 2 numeric mcp-probe --base checkout --mcp-server selected.json
run_case 2 stray ask 'Find label' --provider session --base checkout --read view.ts
unset NYMCODE_MCP_FD
echo NYMCODE-MCP-NEGATIVE-BEGIN
cat host.jsonl preview.jsonl probe.jsonl selected.jsonl numeric.jsonl stray.jsonl
echo NYMCODE-MCP-NEGATIVE-END
""").encode()


def channel(profile, binary, handbook):
    # Match compat.py's immutable, offline Wine carriers. Keep this output
    # separate from release qualification and the portable smoke transcript.
    engine = engine_args()
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C"}
    info = subprocess.check_output([*engine, "info", "--format",
                                    "{{.OSType}} {{.Architecture}} {{json .SecurityOptions}}"],
                                   cwd="/", env=env, timeout=12)
    require(info.startswith(b"linux x86_64 ") and b"name=rootless" in info
            and b"name=seccomp" in info, "Unsupported test engine")
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for path, body in [("nymcode.exe", binary), ("run.sh", SCRIPT), ("handbook.json", handbook)]:
            item = tarfile.TarInfo(path)
            item.size, item.mode = len(body), 0o600 if path == "handbook.json" else 0o755
            archive.addfile(item, io.BytesIO(body))
    arm = profile == "windows-arm64"
    tmp = ("/tmp:rw,noexec,nosuid,nodev,size=320m,mode=1777" if arm
           else "/tmp:rw,nosuid,nodev,size=1024m,mode=1777")
    flags = ["--rm", "--pull=never", "--network", "none", "--read-only", "--user", "65534:65534",
             "--tmpfs", tmp, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
             "--log-driver", "none", "--ulimit", "core=0:0", "-i"]
    suffix = []
    if not arm:
        flags.extend(["--entrypoint", "/bin/sh"])
        suffix = ["-ec", "mkdir -m 0700 /tmp/home; cd /tmp/home; tar -xf -; sh run.sh"]
    proc = subprocess.run([*engine, "run", *flags, IMAGES[profile], *suffix], cwd="/", env=env,
                          input=data.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=1600 if arm else 245)
    require(proc.returncode == 0, f"Wine control failed with exit {proc.returncode}")
    lines = proc.stdout.replace(b"\r\n", b"\n").split(b"\n")
    start, end = b"NYMCODE-MCP-NEGATIVE-BEGIN", b"NYMCODE-MCP-NEGATIVE-END"
    require(lines.count(start) == lines.count(end) == 1, "Missing or duplicated control markers")
    return lines[lines.index(start)+1:lines.index(end)]


def digest(domain, data):
    return sha(b"".join(len(s).to_bytes(8, "little") + s for s in (domain, data)))


def validate(profile, handbook, lines):
    require(len(lines) == 6, "Each case must emit exactly one terminal event")
    source = json.loads(handbook)
    binding = {key: source[key] for key in ("name", "principal", "inventory", "tool")}
    args = json.dumps(source["arguments"], separators=(",", ":"), sort_keys=True).encode()
    binding["id"] = digest(b"bolt.mcp.selection/1", handbook)
    binding["arguments_id"] = digest(b"bolt.mcp.arguments/1", args)

    def event(status, code, **extra):
        return dict(schema="bolt.event/1", event="terminal", seq=1, status=status, exit=code, **extra)

    def unique(items):
        require(len(items) == len(dict(items)), "Duplicate JSON key")
        return dict(items)

    def same(actual, expected):
        return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True)

    host, preview, *denied = [json.loads(line, object_pairs_hook=unique) for line in lines]
    result = host["result"]
    require(same(host, event("answered", 0, result=result)) and result["host"] == HOSTS[profile]
            and result["inference"] is False and result["mcp_stdio"] is True, "Wrong host or MCP role")
    require(same(preview, event("answered", 0, result={"addons": {"skills": [], "mcp": binding}})),
            "Incorrect offline binding or extra profile data")
    require(same(denied, [event("blocked", 2, reason=r) for r in [UNAVAILABLE]*3 + [UNSELECTED]]),
            "Unexpected rejection, disclosure or task activity")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=HOSTS)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "Select a fresh output file")
    binary = (args.capture / "bin" / TARGETS[args.profile] / "nymcode.exe").read_bytes()
    inspect_native(args.profile, binary)
    handbook = (ROOT / "integrations/addons/handbook.json").read_bytes()
    validate(args.profile, handbook, channel(args.profile, binary, handbook))
    result = dict(schema="bolt.windows-mcp-control/1", profile=args.profile, native=False,
                  carrier=IMAGES[args.profile], executable_sha256=sha(binary), script_sha256=sha(SCRIPT),
                  fixture_sha256=sha(handbook), preview="matched", live_exchange=False,
                  blocked=["selected-probe", "selected-ask", "numeric-descriptor", "unselected-ask"])
    with args.out.open("x", encoding="utf-8") as stream:
        print(json.dumps(result, sort_keys=True), file=stream)
    print("Passed Windows MCP client negative controls under Wine", args.profile)


if __name__ == "__main__":
    main()

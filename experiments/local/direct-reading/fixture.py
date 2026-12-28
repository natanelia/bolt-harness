"""Generate one public, read-only example using the real first-turn Rust envelope."""
import argparse
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "integrations/local"), str(ROOT / "scripts")]
import check_sandbox as case
import peer

MESSAGE = "In @./options.py, which day does the weekly report run? Return only the exact value and cite the source."
BODY = "START = 17\nWEEKLY_DAY = 'Thursday'\nMONTHLY = 'last weekday'\n"


def serve(folder):
    class Sample(peer.PrefixSession):
        def __init__(self):
            self.expiry = self.current = None

        def clear(self):
            pass

        def retain(self):
            pass

        def remaining(self):
            return None

        def infer(self, request, checkpoint, pid, profile, key):
            ctx = peer.strict_object(request["prompt"].strip().rsplit("\n", 1)[-1])
            case.require(ctx["goal"] == MESSAGE, "Use the synthetic request only")
            with (folder/"sample").open("x") as f:
                json.dump({k:request[k] for k in ("prompt", "max_tokens", "response_schema")}, f,
                          separators=(",", ":"), ensure_ascii=False)
            return dict(input_tokens=200, output_tokens=4, cached_input_tokens=0,
                        action=case.reply("Thursday", "s1"))

    peer.serve(folder, 128, peer.FIXTURE, Sample(), bytes.fromhex(os.environ["BOLT_LOCAL_SECRET"]))


def generate(binary):
    with tempfile.TemporaryDirectory(prefix="bolt-read-", dir="/tmp") as path:
        root = Path(path)
        project, folder = root/"project", root/"model"
        project.mkdir()
        (project/"options.py").write_text(BODY)
        (project/"preview.py").write_text("WEEKLY_DAY = 'Sunday'\n")
        env = dict(HOME=path, PATH=os.defpath, LANG="C.UTF-8", TERM="xterm-256color",
                   BOLT_LOCAL_SECRET=secrets.token_hex(32))
        with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", folder], cwd=root, env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as child:
            try:
                case.require(select.select([child.stdout], [], [], 5)[0] and child.stdout.readline(), "No fixture")
                with case.terminal(binary, root, env) as chat:
                    case.authorize(chat, "r")
                    output = case.lines(chat.step((MESSAGE + "\r").encode(), case.START))
                    case.require("Thursday" in "\n".join(output), "Expected answer")
                sample = json.loads((folder/"sample").read_text())
                case.require(path not in sample["prompt"] and env["BOLT_LOCAL_SECRET"] not in str(sample),
                             "Not a public envelope")
                return sample
            finally:
                child.terminate()
                child.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        serve(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        args = parser.parse_args()
        print(json.dumps(generate(args.binary.resolve(strict=True)), ensure_ascii=False, sort_keys=True))

#!/usr/bin/env python3
"""Check the local decoder against real guided project frames. No model or network."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "permission-prefix")]
import candidate
import wire
from wire import peer, permissions, require

ONE = "Read @sample.py:1"
TWO = "Read @sample.py:1-2"
SPLIT = "Read @sample.py:1 and @sample.py:2"
FIXTURES = (("r", ONE), ("y", ONE), ("y", TWO), ("y", SPLIT), ("s", permissions.READ))


def check(binary, access, question, trial):
    # Keep just the branch widths. Do not store a raw request.
    with tempfile.TemporaryDirectory(dir=HERE) as tmp, socket.socket(socket.AF_UNIX) as listener:
        root = Path(tmp)
        project, private = root / "project", root / "peer"
        project.mkdir(mode=0o700)
        private.mkdir(mode=0o700)
        source = project / permissions.SOURCE
        source.write_bytes(permissions.BODY)
        key = secrets.token_bytes(32)
        env = dict(PATH="", HOME=tmp, LANG="C.UTF-8", TERM="xterm-256color", BOLT_LOCAL_SECRET=key.hex())
        profile = dict(schema="bolt.local/1", socket=str(private / "peer.sock"), model_sha256=peer.FIXTURE,
                       memory_mib=128, reuse_prefix=True)
        listener.bind(profile["socket"])
        listener.listen(1)
        listener.settimeout(5)
        (private / "profile.json").write_text(json.dumps(profile))
        with wire.terminal(binary, root, env) as chat:
            chat.prompt("/help-level guided", None)
            permissions.permit(chat, root, access)
            frame = {}

            class Inspect:
                expiry = None

                def infer(self, request, checkpoint, pid, cfg, auth):
                    checkpoint()
                    require(pid == chat.child.pid and cfg == profile and auth == key, "Unexpected peer")
                    state = peer.strict_object(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
                    require(state["goal"] == question and state["permissions"]["project_edits"] is (access == "y"),
                            "Unexpected project context")
                    schema = request["response_schema"]
                    require(json.dumps(schema) == json.dumps(candidate.controller()), "Unexpected wire schema")
                    require(state["mode"] == ("chat" if access == "y" else "ask"), "Wrong intent")
                    for name, decoder in (("release", peer), ("trial", trial)):
                        wire_schema = decoder.operation_first(schema)
                        before = json.dumps(wire_schema)
                        result = decoder.guide_actions(request["prompt"], wire_schema)
                        require(json.dumps(wire_schema) == before, "Decoder changed the wire schema")
                        edits = candidate.actions(result, "change")
                        require(candidate.actions(result, "inspect") and candidate.actions(result, "finish"),
                                "Lost the ability to inspect or answer")
                        frame[name] = tuple(next((p["edits"].get("maxItems") for p in edits
                                                  if ("finish" in p) is combined), 0)
                                            for combined in (True, False))
                    if access == "s" and not state["recent"]:
                        return dict(action=dict(op="inspect", path=permissions.SOURCE, start=1, end=1, query=""),
                                    input_tokens=0, output_tokens=0)
                    refs = ([state["recent"][0]["result"]["span"]] if access == "s"
                            else peer._project_spans(state)[0])
                    require(refs, "Missing focus")
                    return dict(action=dict(op="finish", answer=wire.ANSWER, refs=refs),
                                input_tokens=0, output_tokens=0)

            def serve():
                for _ in range(2 if access == "s" else 1):
                    stream, _ = listener.accept()
                    with stream:
                        require(peer.exchange(stream, profile, key, None, Inspect()), "Missing exchange")

            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(serve)
                try:
                    chat.prompt(("/ask " if access == "s" else "") + question, None, wire.ANSWER)
                finally:
                    future.result(timeout=6)
            require(source.read_bytes() == permissions.BODY and list(project.iterdir()) == [source],
                    "Fixture changed")
        return frame


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve(strict=True)
    require(wire.sha(binary) == wire.BINARY and wire.sha(peer.__file__) == wire.PEER,
            "Use the pinned alpha.10 Linux release and local peer")
    trial = candidate.load()
    expected = [((0, 0), (0, 0)), ((1, 1), (1, 1)), ((1, 1), (0, 1)), ((2, 2), (0, 2)),
                ((1, None), (0, None))]
    for (access, question), pair in zip(FIXTURES, expected, strict=True):
        got = check(binary, access, question, trial)
        require((got["release"], got["trial"]) == pair, "Unexpected combined or ordinary edit bound")
        print(permissions.LABELS[access], question, got["release"], "->", got["trial"])
    require(wire.sha(binary) == wire.BINARY and wire.sha(peer.__file__) == wire.PEER, "Changed inputs")


if __name__ == "__main__":
    main()

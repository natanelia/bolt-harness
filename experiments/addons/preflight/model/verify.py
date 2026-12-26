#!/usr/bin/env python3
"""Check the profile preflight and a separate one-shot task using the locked formal tools."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "formal"))
from check import engines, require, run

MODEL = "ProfilePreflight"
EXPECTED = (409, 220, 14)
MUTATIONS = {
    "invalid_profile": ('start == mode = "selected"', r'start == mode \in {"selected","invalid"}', "ProbeScope"),
    "no_history": ('start == mode = "selected"', r'start == mode \in {"selected","noHistory"}', "ProbeScope"),
    "policy_during_discovery": ('send == gate = "current"', r'send == gate \in {"current","policy"}', "DiscoveryOnly"),
    "arguments_in_discovery": ('body == "metadata"', 'body == "arguments"', "DiscoveryOnly"),
    "call_during_probe": ('body == "metadata"', 'body == IF task THEN "metadata" ELSE "tools/call"', "DiscoveryOnly"),
    "accepted_drift": ('matched == list = "match"', r'matched == list \in {"match","drift"}', "ValidMatch"),
    "accepted_mutating": ('matched == list = "match"', r'matched == list \in {"match","mutating"}', "ValidMatch"),
    "release_without_recheck": (r'matched == list = "match" /\ gate = "current"',
                                'matched == list = "match"', "ValidMatch"),
    "raw_arguments_in_preview": ('IF matched THEN "binding"', 'IF matched THEN "arguments"', "MetadataOnly"),
    "match_as_grant": ('accepted == request = "fresh"', r'accepted == request = "fresh" \/ m.matched', "OwnAuthority"),
    "reuse_probe_socket": ('accepted == request = "fresh"',
                          r'accepted == request \in {"fresh","probeSocket"}', "OwnAuthority"),
    "extra_input": ('accepted == request = "fresh"', r'accepted == request \in {"fresh","extraArgs"}', "OwnAuthority"),
    "failed_intent": ('proceed == result = "durable"', r'proceed == result \in {"durable","failed"}', "Durable"),
    "lost_intent_on_restart": ('!.pending = result # "failed"', '!.pending = proceed', "RestartHeld"),
    "reused_handshake": ('IF proceed THEN "discover"',
                         r'IF proceed /\ m.matched THEN "call" ELSE IF proceed THEN "discover"', "FreshCall"),
    "reused_inventory": ('pinned == list = "match"', r'pinned == list = "match" \/ m.matched', "FreshCall"),
    "unlisted_tool": ('pinned == list = "match"', r'pinned == list \in {"match","unlisted"}', "FreshCall"),
    "changed_project": (r'pinned /\ gate = "current"', r'pinned /\ gate \in {"current","project"}', "FreshCall"),
    "revoked_at_call": (r'pinned /\ gate = "current"', r'pinned /\ gate \in {"current","policy"}', "FreshCall"),
    "changed_profile": (r'pinned /\ gate = "current"', r'pinned /\ gate \in {"current","profile"}', "FreshCall"),
    "model_payload": ('body == "fixed"', 'body == "model"', "Arguments"),
    "repeat_on_ack": (r'repeat == m.socket /\ ~m.pending', 'repeat == ~m.pending', "Once"),
    "retry_on_unknown": (r'repeat == m.socket /\ ~m.pending', 'repeat == m.pending', "Once"),
    "partial_ack": ('settled == outcome = "ack"', r'settled == outcome \in {"ack","partial"}', "Uncertain"),
    "dropped_settlement": ('settled == outcome = "ack"',
                           r'settled == outcome \in {"ack","syncFailed"}', "Uncertain"),
    "show_after_revocation": (r'disclose == ~m.pending /\ gate = "current"', 'disclose == ~m.pending', "Advisory"),
    "show_on_loss": (r'disclose == ~m.pending /\ gate = "current"', 'disclose == gate = "current"', "Advisory"),
}

# The extra invariants assert that the given state is impossible. A genuine
# counterexample demonstrates that the positive or denial path is reachable.
WITNESSES = {
    "ProbeOnly": r'm.matched /\ m.pc = "done" /\ m.request = "noneSelected" /\ m.calls = 0',
    "ProbeRevoked": r'm.pFrames = 1 /\ m.stoppedBy = "policy" /\ ~m.matched',
    "ProbeDeniedLate": r'm.pList = "match" /\ m.pGate = "profile" /\ m.output = "none"',
    "CheckedAndCalled": r'm.matched /\ m.shown /\ m.calls = 1 /\ m.tFrames = 3',
    "SkippedProbe": r'm.probe = "skip" /\ m.pFrames = 0 /\ m.shown',
    "RevokedTask": r'm.matched /\ m.tList = "match" /\ m.dispatch = "policy" /\ m.calls = 0',
    "UnapprovedTask": r'm.matched /\ m.request = "extraArgs" /\ m.journal = "none"',
    "DifferentInventory": r'm.matched /\ m.tList = "drift" /\ m.tFrames = 3 /\ m.calls = 0',
    "IntentBeforeCrash": r'm.journal = "restart" /\ m.pending /\ m.pc = "done" /\ m.calls = 0',
    "LostAck": r'm.pc = "done" /\ m.reply = "lost" /\ m.pending /\ m.calls = 1 /\ ~m.shown',
    "ConfirmedButWithheld": r'm.reply = "ack" /\ m.review = "project" /\ ~m.pending /\ ~m.shown',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Run pinned TLC instead of tla-ts.")
    engine, cmd, version = list(engines(parser.parse_args().tlc_jar))[-1]
    if engine == "tlc":
        cmd.insert(1, "-XX:TieredStopAtLevel=1")
    text = (HERE / (MODEL + ".tla")).read_text(encoding="utf-8")
    cfg = (HERE / (MODEL + ".cfg")).read_text(encoding="utf-8")
    coverage = run(cmd, MODEL, text, cfg)
    require(coverage == EXPECTED, f"Unexpected model coverage {coverage}")
    mutations, witnesses = {}, {}
    for label, (site, replacement, rule) in MUTATIONS.items():
        require(text.count(site) == 1, f"Ambiguous mutation {label}")
        mutations[label] = run(cmd, MODEL, text.replace(site, replacement), cfg, rule)
    body, marker = text.rsplit("\n", 2)[:2]
    require(marker and set(marker) == {"="}, "Unexpected TLA+ module terminator")
    for label, condition in WITNESSES.items():
        probe = "Unreachable" + label
        test = f"{body}\n{probe} == ~({condition})\n{marker}\n"
        witnesses[label] = run(cmd, MODEL, test, cfg + f"\nINVARIANT {probe}\n", probe)
    print(json.dumps(dict(engine=engine, version=version, model=hashlib.sha256(text.encode()).hexdigest(),
                          config=hashlib.sha256(cfg.encode()).hexdigest(), generated=coverage[0],
                          distinct=coverage[1], depth=coverage[2], mutations=mutations,
                          witnesses=witnesses), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

"""Offline checks for private import layout, path selection and in-chat navigation."""
from pathlib import Path

import audit_sandbox11 as base
from check_release10 import sandbox_identity
from check_release12 import VERSION, EXECUTABLE
from release_bundle import read, require, sha


def siblings(image):
    """Parent traversal is syntactically allowed, but cannot escape the private tree."""
    for name, code, calls in (
        ("Missing script @./bill.mjs", 5, ["run", "run"]),
        ("Wrong folder @./bill.mjs", 5, ["run", "run"]),
        ("Above parent @./bill.mjs", 5, ["run", "run"]),
        ("Cross folder argument @./bill.mjs", 2, ["run"]),
        ("Clashing name @./bill.mjs @./project/bill.mjs", 2, ["run"]),
        ('Test @./bill.mjs with @"../Cart Library/fees.mjs" increased by 35', 5, ["change", "run", "finish"]),
        ('Run @"../Cart Library/label.ts" with @./values.ts', 5, ["run", "finish"]),
        ("Run @./rates/print.py against @../other/rate.py", 5, ["run", "finish"]),
    ):
        ran = calls[-1] == "finish"
        yield dict(case=name, calls=calls, exit=code, guest_profile="linux-amd64/qemu-checkpoint/1" if ran else None,
                   guest_attempts=int(ran), host_changes=False, image=image if ran else None, verified=False,
                   script_exits=[0] if ran else [])


def nested(image):
    pair = '@./bill.mjs @"../../packages/Core Kit/fees.mjs"'
    for goal, attempts, code, output in (
        ("Missing import @./bill.mjs", 2, 5, None),
        ("Above all copies " + pair, 2, 5, None),
        ("Backtrack " + pair, 1, 2, None),
        ("Wrong script " + pair, 1, 2, None),
        ("Unopened neighbor " + pair, 2, 5, None),
        ("Run " + pair, 1, 5, "total 2950"),
        ("Increase the fee by 35 and test " + pair, 1, 5, "total 2985"),
        ('Run @"../../packages/Core Kit/total.ts" with @./values.ts', 1, 5, "base 840"),
        ("Run @../../../other/verify.py with @./rates.py", 1, 5, "rate 41"),
        ("Recheck " + pair, 1, 5, "total 2985"),
    ):
        ran = output is not None
        actions = ["change"] if goal.startswith("Increase ") else []
        actions.extend(["run"] * attempts)
        if ran:
            actions.append("finish")
        yield dict(goal=goal, calls=actions, exit=code, host_changes=False, verified=False, stdout=output,
                   image=image if ran else None, script_exits=[0] if ran else [], guest_attempts=int(ran))


def audit(release, folder):
    require(release.version == VERSION and release.linux["sha256"] == EXECUTABLE, "Wrong sandbox build")

    def script(name):
        return sha(read(Path(__file__).with_name("check_" + name + ".py")))

    identity = sandbox_identity(release)
    checker = identity.pop("checker")
    peer = script("sandbox")

    def row(driver, **details):
        return dict(schema="bolt.sandbox-check/1", driver=script(driver), **identity, **details)

    additions = dict(
        nested=row("sandbox_nested", tasks=10, decisions=19, prior=False, guest=True, checker=checker,
                   cases=list(nested(release.image)), drivers={"check_sandbox.py": peer,
                   "check_sandbox_streams.py": script("sandbox_streams")}),
        tab=row("sandbox_refs", navigation=script("sandbox_tab"), sandbox=peer, after_revocation=0,
                disclosure="two explicit references", previews=3, requests=1, suggestion_source_opens=0,
                widths=[40, 80, 114], stopped=["state", "hidden", "link", "paste", "saved choice changed"]),
        session_switch=row("session_switch", audit_driver=script("sandbox_session"), driver_peer=peer,
                           checked_turns=[3, 1], drafts_restored=False, export_without_grant=False,
                           failed_open_preserved_context=True, local_requests=11, navigation_requests=0,
                           originals_unchanged=True, scopes=3))
    proof = base.replay(release, folder, additions, layout_cases=list(siblings(release.image)))
    return dict(proof, nested_launches=5, nested_refusals=5, suggestion_source_opens=0,
                tab_widths=additions["tab"]["widths"], session_navigation_requests=0)

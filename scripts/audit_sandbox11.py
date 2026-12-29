"""Offline checks for the Linux alpha.11 terminal and guest transcripts. Does not launch Bolt."""
from pathlib import Path

import check_release10 as earlier
from release_bundle import encode, exact, parse, read, require, sha

SHARED = {"sandbox": earlier.sandbox_check, "absence": earlier.absence_check, "host": earlier.host_check,
          "permissions": earlier.permissions_check}
# Freeze exact scripted case order, goals, memberships, calls, exits and open counts.
# These four vectors are independent of the build and match the 37d41ad controls.
VECTORS = {
    "folders": ("tasks", "523d141b4e3ce8c23931731aec1d365cab4c1f3dd5f9dd7eff8f5ed46beaf6e1"),
    "search": ("cases", "f0fa70ec08ec2902c16fd35937192777fca8c47a182c1b5ce270bf8d49003ec0"),
    "layout": ("cases", "be6c95f96cc6f62906a2820887c12ca809ff67e38df848343c799feb5afb4932"),
    "walks": ("searches", "75e204e9f01768f374b83f8fc2ace754d88d3cbbca274fa75a41e319f4dba543"),
}


def script_outputs(release):
    # Independent of the fixture programs. Require exact bytes and exits for
    # each pipe, including all decisions after a prevented disclosure.
    cases = []
    for name, out, err, outcome, status in (
        ("pair.py", 4096, 4096, "visible", 7),
        ("extra.py", 6, 4097, "over-limit", None),
        ("accent.mjs", 4096, 2, "visible", 0),
        ("extra.ts", 4097, 0, "over-limit", None),
        ("binary.py", 6, 1, "withheld", 0),
        ("control.ts", 1, 6, "withheld", 0),
        ("marker.py", 6, 11, "withheld", 0),
        ("split.py", 4096, 4, "visible", 0),
        ("again.py", 3, 0, "visible", 0),
    ):
        stopped = status is None
        cases.append(dict(name=name, stdout=out, stderr=err, outcome=outcome,
                          actions=["run"] if stopped else ["run", "finish"], exit=3 if stopped else 5,
                          script_exits=[status], image=release.image, verified=False,
                          host_changes=False, guest_profile="linux-amd64/qemu-checkpoint/1"))
    return cases


def audit(release, folder):
    return replay(release, folder, {})


def replay(release, folder, extra, *, layout_cases=None):
    """Keep the original inventory mandatory when a newer release adds checks."""
    def driver(suffix):
        return sha(read(Path(__file__).with_name("check_sandbox" + suffix + ".py")))

    peer = driver("")
    identity = earlier.sandbox_identity(release)
    checker = identity.pop("checker")
    rows = [dict(selection=selection, nested=nested, current_hit=True, subsequent_opens=3,
                 disk_hits=[[False, True], [True, True], [True, False]], refused=True, false_absence=False)
            for selection in ("cross-folder", "project") for nested in (False, True)]
    expected = dict(
        refs=dict(refused=13, stale=1, private_edits=1, grants=2, decisions=10, host_changes=False),
        preview=dict(previews=23, grants=3, decisions=4, host_changes=False),
        folders=dict(local=18, decisions=20, peer=peer),
        search=dict(control=False, stale_checked=True, decisions=32, peer=peer, host_changes=False),
        layout=dict(tasks=8, decisions=14, checker=checker, driver_peer=peer, guest=True),
        streams=dict(tasks=9, decisions=16, checker=checker, driver_peer=peer, guest=True, cases=script_outputs(release)),
        walks=dict(control=False, decisions=0, fixture=peer),
        moves=dict(control=False, project_only=False, decisions=0, peer=peer, observer=driver("_walks"), rows=rows),
        session=dict(control=False, decisions=18, draft_restored=False, export_without_grant=False, host_changes=False,
                     replayed=[5, 6], exits=[5, 0, 0, 0, 5, 0], observer=driver("_session")))
    if layout_cases is not None:
        expected["layout"]["decisions"] = sum(len(row["calls"]) for row in layout_cases)
    digests = {}

    def transcript(name):
        raw = read(folder / (name + ".json"))
        digests[name] = sha(raw)
        return raw

    require(not (extra.keys() & (SHARED.keys() | expected.keys())), "Duplicate report name")
    require({p.stem for p in folder.glob("*.json")} == SHARED.keys() | expected.keys() | extra.keys(),
            "Incomplete or unexpected Sandboxed reports")
    checked = {name: verifier(release, transcript(name)) for name, verifier in SHARED.items()}
    for name, fields in expected.items():
        report = parse(transcript(name))
        if name in VECTORS:
            key, pin = VECTORS[name]
            cases = report.pop(key)
            if name == "layout" and layout_cases is not None:
                exact(cases, layout_cases, "sibling imports")
            else:
                require(sha(encode(cases)) == pin, "Changed recorded cases for " + name)
            if name == "layout":
                require(all(row["image"] == release.image for row in cases if row["guest_attempts"]),
                        "Different guest for sibling imports")
            checked[name] = {key: len(cases)}
        which = peer if name == "session" else driver("_" + name)
        exact(report, dict(schema="bolt.sandbox-check/1", **identity, driver=which, **fields), name + " report")
    for name, report in extra.items():
        exact(parse(transcript(name)), report, name + " report")
    return dict(checked, reports=digests, script_outputs=9, moving_matches=len(rows), checkpoint_turns=6, inference=False)

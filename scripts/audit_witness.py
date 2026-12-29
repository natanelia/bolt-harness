"""Tie the independent guest probe and stale-link repair to an exact release."""
import archived10
from package import ROOT
from recorded_drivers import historical_recorder
from release_bundle import MIB, encode, exact, parse, read, require, sha


def witness_check(release, path, dist):
    """Reconcile an independent guest probe, task traces and add-on grants."""
    import audit_lanes as lanes
    import audit_offline as offline
    names = ["offline/doctor-guest.json", "offline/agent-addons.json", "lanes/report.json",
             "lanes/scripted.trace.jsonl", "lanes/correct.trace.jsonl",
             *(f"lanes/{case}.jsonl" for case in lanes.CASES)]
    require(all(not item.is_symlink() for item in (path, path / "offline", path / "lanes", path / "platforms"))
            and read(path / "platforms/builds.jsonl") == release.files[release.platforms + "builds.jsonl"],
            "Different build manifest or linked witness directory")
    files = {name: sha(read(path / name, 2 * MIB)) for name in names}
    timing = lanes.audit(path / "lanes")
    index = parse(read(path / "lanes/report.json"))
    require(index["binary"] == release.linux["sha256"] and index["checker"] == release.checker,
            "Different lane witness or checker")
    approved = lanes.stream(path / "lanes", "correct", index["tasks"]["correct"])[-1]["receipt"]
    probe = parse(read(path / "offline/doctor-guest.json"))
    keys = ("status", "checker", "contract", "base", "candidate", "patch_digest", "before",
            "after", "usage", "host_changes", "unresolved_effects", "runner")
    elapsed, first = probe["elapsed_us"], probe["first_eligible_us"]
    require(type(elapsed) is type(first) is int and 0 < first <= elapsed <= 155_000_000,
            "Invalid guest probe timing")
    exact(probe, dict(schema="bolt.guest-probe/1", sha256=release.linux["sha256"], replayed=True,
                      probe=dict(route="guest", fixture="lanes", inference=False, guest_verified=True,
                                 entitlement="unknown"), elapsed_us=elapsed, first_eligible_us=first,
                      **{k: approved[k] for k in keys}), "installed guest probe")
    # The .10 captures used the previous peer. The .11 and .12 peer must match
    # the current input bytes, including when checked inside a distribution.
    require(release.version in ("5.0.0-alpha.10", "5.0.0-alpha.11", "5.0.0-alpha.12"), "Unknown lane study")
    selection = offline.expected(release.linux["sha256"], None)["agent-addons.json"]
    checksum = archived10.recorder if release.version == "5.0.0-alpha.10" else offline.sha
    selection["inputs"] = {name: historical_recorder(ROOT / name) if name.endswith("handbook.py") else checksum(ROOT / name) for name in offline.INPUTS}
    exact(parse(read(path / "offline/agent-addons.json")), selection, "add-on authority")
    require(all(sha(read(path / k, 2 * MIB)) == v for k, v in files.items()),
            "Lane records changed during replay")
    bundled = dist and any(release.series + name in dist.common for name in files)
    if bundled:
        require(all(dist.common.get(release.series + k) == v for k, v in files.items()),
                "Packaged lane records differ")
        if release.version in ("5.0.0-alpha.11", "5.0.0-alpha.12"):
            require(all(dist.common.get(k) == v for k, v in selection["inputs"].items()),
                    "Packaged add-on drivers differ")
    return dict(sha256=sha(encode(files)), bundled=bool(bundled), checker=index["checker"],
                candidate=approved["candidate"], passed=approved["after"]["passed"], timing=timing,
                probe_us=elapsed, trials=len(index["tasks"]), scripted=True)

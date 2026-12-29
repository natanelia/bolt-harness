"""Replay a versioned local prefill study. Never run the observed client."""
from package import ROOT
from release_bundle import encode, exact, parse, read, require, sha

DRIVERS = {"5.0.0-alpha.10": "prefix.py", "5.0.0-alpha.11": "preview11.py",
           "5.0.0-alpha.12": "preview12.py"}


def prefix_check(release, path, dist):
    """Check the paired captures without opening a socket or loading a model."""
    import subprocess
    import sys
    require(not path.is_symlink(), "Linked local prefix directory")
    scripted, paired = path / "scripted.jsonl", path / "paired.jsonl"
    data = {p: read(p, 128 * 1024) for p in (scripted, paired)}
    header = parse(data[paired].partition(b"\n")[0])
    cfg = header.get("config") if isinstance(header, dict) else None
    require(isinstance(cfg, dict) and cfg.get("binary") == release.linux["sha256"]
            and cfg.get("scripted") == sha(data[scripted]), "Wrong controller or preflight for the local prefix trial")
    if release.version in ("5.0.0-alpha.11", "5.0.0-alpha.12"):
        # Compare the observations themselves, even if the recorder and the
        # digest of the separate control agree. Never treat a matching byte
        # count as proof of identical prompts or of reuse by a provider.
        fixed = data[scripted].splitlines()[1:-1]
        require(len(fixed) == 36 and data[paired].splitlines()[1:37] == fixed,
                "Displayed request sizes, permissions or order differ from the retained control")
    # The prefix replay uses its own import path and checks the identities of
    # the recorder, peer, protocol, route, model and controller. Never load code
    # from the supplied observation directory.
    require(release.version in DRIVERS, "Unknown local prefill study")
    script = ROOT / "experiments/local/permission-prefix" / DRIVERS[release.version]
    try:
        replay = subprocess.run([sys.executable, "-ISB", script, "--audit", paired.resolve(),
                                 "--scripted", scripted.resolve()], timeout=20, stdin=subprocess.DEVNULL,
                                capture_output=True, cwd=ROOT)
    except subprocess.TimeoutExpired:
        raise ValueError("Local prefix replay timed out") from None
    require(replay.returncode == 0 and len(replay.stdout) < 8192, "Incomplete local prefix replay")
    summary = parse(replay.stdout)
    exact([summary[k] for k in ("form", "questions", "pairs", "decoder_calls", "stable_envelopes", "scopes")],
          ["paired", 18, 16, 72, 1, 2], "permission coverage")
    samples = summary["breakdown"]
    exact([samples[k]["requests"] for k in ("changed", "reselected", "within_task", "initial", "after_forget")],
          [12, 4, 18, 1, 1], "permission transition types")
    for boundary in ("initial", "after_forget"):
        require(samples[boundary]["cached_input_tokens"] == 0, "Reused prompt at a cold boundary")
    require(all(read(p, 128 * 1024) == raw for p, raw in data.items()), "Local prefix captures changed")
    files = {release.series + "prefix/" + p.name: sha(raw) for p, raw in data.items()}
    bundled = dist and any(k in dist.common for k in files)
    if bundled:
        require(all(dist.common.get(k) == v for k, v in files.items())
                and dist.common.get("integrations/local/peer.py") == cfg["peer"]
                and all(dist.common.get(k) == v for k, v in cfg["drivers"].items()),
                "Packaged prefix evidence or its peer differs")
    return dict(sha256=sha(encode(files)), bundled=bool(bundled), script_actions=True,
                provider_cache_observed=False, local_model=cfg["model_identity"], **summary)

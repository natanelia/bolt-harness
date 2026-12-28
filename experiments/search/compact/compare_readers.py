#!/usr/bin/env python3
"""A head-to-head test of the alpha.11 reader and the compact alternatives."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import prepare
from release_bundle import MIB, parse, read, require

LABELS = HERE / "builds.json"


def arms(trials):
    require(trials.get("release") == 3 and type(trials["release"]) is int and len(trials) > 1,
            "Expected the alpha.11 release and at least one experimental build")
    order = {}
    for name, n in sorted(trials.items()):
        if name != "release":
            require(name in prepare.CONFIGS and type(n) is int and n == prepare.CONFIGS[name][0],
                    "Wrong reader count or treatment")
        order[name + "-single"] = (name, 0)
        order[name + "-parallel"] = (name, n)
    return order


def check_builds(trials, labels, pins):
    arms(trials)
    require(set(pins) == set(prepare.CONFIGS), "Missing compiled identity")
    for name in trials.keys() - {"release"}:
        pin = pins[name]
        readers, pages = prepare.CONFIGS[name]
        require(pin["version"] == prepare.release.VERSION and pin["base"] == prepare.release.CONTROLLER
                and pin["name"] == name and pin["readers"] == readers and pin["pages_per_helper"] == pages
                and labels[name]["sha256"] == pin["sha256"], "Changed experimental build")


def protocol():
    # Retain the previous experiment's input generator, PTY, Codex tool,
    # strict response comparison, validation cases and timing protocol.
    spec = spec_from_file_location("compact_dispatch", HERE.parent / "dispatch/measure.py")
    study = module_from_spec(spec)
    spec.loader.exec_module(study)
    study.SCHEMA = "bolt.compact-reader/1"
    study.BASE = prepare.release.EXECUTABLE
    study.arms = arms
    previous, measure, validated = study.methods, study.measure, study.validated

    def methods():
        names = (Path(__file__).resolve(), HERE / "reader.patch", HERE / "prepare.py", LABELS)
        return {**previous(), **{p.name: study.digest(p) for p in names}}

    def run(args, root, emit):
        pins = parse(read(LABELS, MIB))
        for name, count, file in args.reader:
            require(name in prepare.CONFIGS and count == str(prepare.CONFIGS[name][0])
                    and prepare.verify(name, Path(file)) == pins[name], "Expected a checked candidate")
        measure(args, root, emit)

    def audit(stream):
        header, samples = validated(stream)
        check_builds(header["trials"], header["binaries"], parse(read(LABELS, MIB)))
        return header, samples

    study.methods, study.measure, study.validated = methods, run, audit
    return study


if __name__ == "__main__":
    protocol().main()

"""Offline readback of a reviewed set of app downloads and a clean Linux installation."""
import argparse
import json
from pathlib import Path
import tarfile
import zipfile
from dataclasses import dataclass
from types import ModuleType

from check_release10 import host_check
import package_apps as apps
from release_bundle import LINUX, encode, exact, parse, read, readback_check, require, sha


@dataclass(frozen=True)
class Review:
    """Only release scripts choose the pins. A report cannot select its verifier."""
    gate: ModuleType
    cut: str
    manifest: str
    launch: str
    companion: tuple[str, str] | None = None

    @property
    def notes(self):
        return self.gate.LAB / "downloads"

    def metadata(self, data, pins):
        gate = self.gate
        checked = data["checked"]
        if gate.VERSION == "5.0.0-alpha.10":
            return checked["build"]["sha256"]
        require(gate.VERSION in ("5.0.0-alpha.11", "5.0.0-alpha.12")
                and data["schema"] == "bolt.release-check/2"
                and data["not_checked"] == [] and checked.get("inputs") == gate.INPUTS
                and set(checked) == {"inputs", *gate.OPTIONAL},
                f"Incomplete {gate.VERSION} release")
        exact(checked["apps"], pins, "approved app hashes")
        return checked["dist"]["metadata"]

    def sandbox(self, result):
        """Do not accept a missing or stale access exercise under a new release pin."""
        if self.gate.VERSION == "5.0.0-alpha.10":
            return  # The first compact app had no cross-folder permission.
        expected = dict(root="examples/checkout/shop", sibling="../tests/test_checkout.py",
                        model_connected=False, found="test_checkout.py:7", lines=[7, 9],
                        denied="Blocked Choose an eligible source path inside this project.",
                        restart="Blocked No source files selected. Use --scope, --file, --context or --read.")
        if self.gate.VERSION == "5.0.0-alpha.12":
            expected.update(picker="filled then cleared", denied_names=True,
                            restart="Blocked No source files selected. Use /permissions for this project "
                                    "or /read PATH for one file.")
        exact(result, expected, "installed cross-folder permissions")

    def receipts(self, folder, release):
        gate = self.gate
        data = parse(read(folder / "gate-replay.json"))
        claimed = data.pop("evidence_sha256")
        require(claimed == self.cut == sha(encode(data)), "Release selection differs")
        require(data["version"] == release.version == gate.VERSION and data["production_ready"] is False,
                "Wrong release in download report")
        exact(data["platform_records"], release.summary(), "platform records")
        checked = data["checked"]
        raw = read(folder / "readback.json")
        require(sha(raw) == checked["llvm"]["report_sha256"], "Different LLVM report")
        name = apps.archive_name(LINUX, gate.VERSION)
        path = folder / apps.SUMS
        require(sha(read(path)) == self.manifest, "Different app checksums")
        pins = apps.checksums(path)
        names = {apps.archive_name(t, gate.VERSION) for t in apps.packages.TARGETS}
        require(set(pins) == names and sha(read(path)) == self.manifest, "Unexpected app inventory")
        raw = read(folder / "app-install.json")
        require(sha(raw) == self.launch, "Installation report differs")
        app = parse(raw)
        require(app["schema"] == "bolt.app-install/2" and app["archive"] == name and app["sha256"] == pins[name],
                "Wrong installed app")
        self.sandbox(app.get("sandbox"))
        install = app["installation"]
        host_check(release, encode(install["host"]))
        metadata = self.metadata(data, pins)
        require(install["build_sha256"] == metadata and install["checker"] == release.checker
                and install["vouchers"]["binary"] == install["interrupt"]["binary_sha256"] == release.linux["sha256"],
                "Installation does not match this release")
        return pins, checked, app

    def audit(self, dist=None, *, portable=None, llvm=None, installed=None, folder=None, local=None):
        gate = self.gate
        folder = self.notes if folder is None else folder
        require(dist or not (portable or llvm), "Supply --dist to inspect downloads")
        release = gate.records(gate.LAB, gate.LAB / "inputs.json.gz")
        pins, checked, app = self.receipts(folder, release)
        require(self.companion is not None or local is None, "No reviewed companion for this release")
        companion = {}
        if self.companion is not None:
            from local_receipts import load, verify
            filename, pin = self.companion
            companion["companion"] = verify(load(folder / "local"), pin, filename, app, checked["local"], local)
        if installed:
            # Pids, wall time and temporary names are absent. This replay is for
            # the same kernel and launch procedure, not other native environments.
            exact(parse(read(installed)), app, "clean installation replay")
        if dist:
            bundle = gate.distribution(release, dist)
            exact(bundle.archives, checked["dist"]["archives"], "developer archive hashes")
            exact(apps.check(portable or dist / "apps", bundle), pins, "portable archive hashes")
            require(app["files"] == 1 + len(apps.select(bundle.common)), "Installation file count differs")
            for file, digest in (("check_app_install.py", app["driver"]), ("check_statusline.py", app["terminal"]),
                                 ("check_host_cancel.py", app["installation"]["interrupt"]["driver_sha256"]),
                                 ("check_vouchers.py", app["installation"]["vouchers"]["driver"])):
                require(bundle.common.get("scripts/" + file) == digest, "Different install driver " + file)
            if llvm:
                exact(readback_check(release, bundle, llvm, folder / "readback.json"),
                      checked["llvm"], "LLVM pairing")
        return dict(schema="bolt.download-replay/1", release=self.cut, version=gate.VERSION,
                    app_archives_checked=len(pins) if dist else 0,
                    developer_archives_checked=len(checked["dist"]["archives"]) if dist else 0,
                    ir_archive_checked=bool(llvm), extra_install_report_matched=bool(installed),
                    recorded_install=app["archive"], installed_files=app["files"],
                    programs_executed=False, publisher_authenticated=False, **companion)

    def main(self, description):
        parser = argparse.ArgumentParser(description=description)
        parser.add_argument("--dist", type=Path, help="Developer archives with their original SHA256SUMS")
        parser.add_argument("--apps", type=Path, help="Alternate app directory, defaults to DIST/apps")
        parser.add_argument("--llvm", type=Path, help="Paired all-target LLVM IR ZIP")
        parser.add_argument("--installed", type=Path, help="Compare a repeat report from the same Linux setup")
        if self.companion is not None:
            parser.add_argument("--local", type=Path, help="Read the optional Linux local model archive")
        args = parser.parse_args()
        try:
            result = self.audit(args.dist, portable=args.apps, llvm=args.llvm, installed=args.installed,
                                local=getattr(args, "local", None))
            print(json.dumps(result, sort_keys=True))
        except (KeyError, OSError, TypeError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
            parser.error(str(error))

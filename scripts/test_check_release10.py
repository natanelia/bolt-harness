"""Small synthetic release fixtures. No compiler, CLI, project, container or model runs."""
from contextlib import redirect_stdout
import gzip
import io
from pathlib import Path
import re
import struct
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import audit_addons
import check_release10 as gate
import check_churn
import compat
import test_package
from check_release10 import encode, examples, package, package_ir, parse, sha, verify_release


REVISION = "b" * 40
SOURCE = "a" * 40
CORE = "bh.bolt_core-1.bolt_core.2-cgu.0.rcgu.o.rcgu.ll"
TOOLS = gate.platform.TOOLS
SCRIPTS = Path(__file__).resolve().parent
NATIVE = package.inspect_native


class HistoricalInputs(unittest.TestCase):
    def test_release_identity_comes_from_trusted_inputs(self):
        files = gate.input_files()
        with self.assertRaisesRegex(ValueError, "Wrong release inputs"):
            gate.build_records(gate.LAB, files, "5.0.0-alpha.11")
        original = files.copy()
        records = gate.build_records(gate.LAB, files, gate.VERSION)
        self.assertEqual(files, original)
        self.assertEqual((records.title, records.platforms, records.series),
                         (gate.TITLE, gate.PLATFORMS, gate.SERIES))

    def test_current_build_never_supplies_alpha10_evidence(self):
        with patch.object(gate.platform, "version_at", return_value="5.0.0-alpha.11"), \
             patch.object(gate.platform, "current_inputs", side_effect=AssertionError("live source")):
            data = gate.input_files()
            self.assertEqual(package.package_version(data), gate.VERSION)
            gate.check_inputs(gate.read(gate.LAB / "inputs.json.gz", 2 * gate.MIB), gate.ARCHIVED_CONTROLLER, data)

    def test_only_the_pinned_linux_receipt_can_use_the_archive(self):
        with self.assertRaisesRegex(ValueError, "Unexpected alpha.10 Linux"):
            gate.receipt_inputs("f" * 64)

    def test_only_reviewed_readers_can_replay_the_old_drivers(self):
        archive = gate.archived10
        for name, (recorded, reviewed) in archive.RECORDS.items():
            path = gate.ROOT / name
            with self.subTest(name=name):
                self.assertEqual(sha(path.read_bytes()), reviewed)
                self.assertEqual(archive.recorder(path), recorded)
                self.assertNotEqual(recorded, reviewed)
                with patch.dict(archive.RECORDS, {name: (recorded, "f" * 64)}), \
                     self.assertRaisesRegex(ValueError, "Unreviewed"):
                    archive.recorder(path)

    def test_new_measurements_bind_the_current_peer(self):
        import revision3_cli as lab
        build = gate.records(gate.LAB)
        live = lab.registration(build.linux, 100)
        old = lab.registration(build.linux, 100, archived=True)
        self.assertEqual(live["drivers"]["peer.py"], sha(lab.read.LOCAL.read_bytes()))
        self.assertEqual(old["drivers"]["peer.py"], gate.archived10.pinned(lab.read.LOCAL))
        self.assertNotEqual(old, live)

    def test_archive_requires_its_own_pin(self):
        original = gate.read(gate.LAB / "inputs.json.gz", 2 * gate.MIB)
        with patch.object(gate, "read", return_value=original + b"another member"), \
             self.assertRaisesRegex(ValueError, "Changed alpha.10"):
            gate.historical_inputs()


def native(label, data):
    # Non-Linux labels are inert slice markers. Real ELF layout is checked
    # for both Linux fixtures using the package's existing minimal images.
    if label.startswith("linux"):
        return NATIVE(label, data)
    if label.startswith("windows"):
        return dict(libraries=["kernel32.dll"])
    return dict(libraries=["/usr/lib/libSystem.B.dylib"], minimum_macos="13.0.0",
                ad_hoc_pages_verified=1 if label == "macos-arm64" else None)


def put(path, raw):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(raw)
    return path


def jsonl(rows):
    return b"".join(encode(row) + b"\n" for row in rows)


def guest():
    layer = b"synthetic layer"
    config = encode(dict(architecture="amd64", os="linux", config={"User": "65534:65534", "Entrypoint": ["/vm/boot"]},
                         rootfs=dict(diff_ids=["sha256:" + sha(layer)])))
    names = ["blobs/sha256/" + sha(b) for b in (config, layer)]
    manifest = encode([dict(Config=names[0], Layers=names[1:], RepoTags=[])])
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as bundle:
        for name, data in zip([*names, "manifest.json"], (config, layer, manifest), strict=True):
            item = tarfile.TarInfo(name)
            item.size = len(data)
            bundle.addfile(item, io.BytesIO(data))
    return "sha256:" + sha(config), out.getvalue()


def source(image):
    cargo = f'name = "bolt-harness"\nversion = "{gate.VERSION}"\n'.encode()
    files = {k: b"sample" for k in examples.REQUIRED - {"BUILD.json"}}
    files.update({"Cargo.toml": b"[package]\n" + cargo, "Cargo.lock": b"[[package]]\n" + cargo,
                  "src/contract.rs": b'const POLICY: &str = "test";\n',
                  "src/guest.rs": f'const CHECKPOINT_IMAGE: &str = "{image}";\n'.encode(),
                  package_ir.CORE_MANIFEST: b"[package]\n", "build.rs": b"",
                  "scripts/smoke.sh": (SCRIPTS / "smoke.sh").read_bytes(),
                  "scripts/bench_churn.py": (SCRIPTS / "bench_churn.py").read_bytes(),
                  "THIRD_PARTY_NOTICES.txt": b"sample"})
    files["build.rs"] = "".join(f'    "{k}",\n' for k in sorted(files) if package.checker_input(k)).encode()
    return files


def smoke(label, checksum, script):
    lines = [f"Profile  {label}  " + ("native" if label == gate.LINUX else "compatibility only"),
             "Executable SHA-256  " + checksum, "Smoke SHA-256  " + sha(script)]
    if label != gate.LINUX:
        lines.append("Carrier  " + compat.IMAGES[label])
    lines.extend(["wine-10.7" if label.startswith("windows") else "Linux test " + label.split("-")[1].replace("arm64", "aarch64"),
                  "bh " + gate.VERSION, f"Bolt {gate.VERSION}   ·   {label.replace('-arm64', '-aarch64')}",
                  "  Linux guest   " + ("not probed" if label == gate.LINUX else "unsupported host profile"),
                  "  Profile       linux-amd64/qemu-checkpoint/1", "  No inference or project code ran.",
                  "MCP preflight blocked " + ("on unsupported platform" if label.startswith("windows") else
                                              "without launcher descriptor")])
    lines.extend(re.findall(r"^ *echo '([^']+ passed)'$", script.decode(), re.M))
    return ("\n".join([*lines, "BOLT-PORTABLE-PASS"]) + "\n").encode()


def platform(label, source_id, image):
    arm = label.endswith("arm64")
    body = bytes(test_package.LinuxLayout.image(arm)) if label.startswith("linux") else struct.pack(
        "<IIII", 0, 0x100000C if arm else 0x1000007, 0, 0)
    markers = verify_release.PLATFORM_MARKERS[label.split("-")[0]]
    body += "\n".join([label, source_id, image, *markers, *verify_release.DIRECT_MARKERS]).encode()
    target = gate.TARGETS[label]
    triple = target.removesuffix("llvm")
    if label.startswith("macos"):
        triple = ("arm64" if arm else "x86_64") + "-apple-macosx13.0.0"
    modules, files = [], {}
    for name, count in (("bh.ll", 2), ("modules/" + CORE, 1)):
        item = (label + name).encode()
        modules.append(dict(file=Path(name).name, path=name, target=triple, definitions=count, declarations=1,
                            verified=True, verifier="LLVMVerifyModule", bytes=len(item), sha256=sha(item),
                            rustc=TOOLS["compiler"], llvm=gate.platform.LLVM))
        files[label + "/" + name] = item
    raw = encode(dict(schema="bolt.llvm/1", revision=REVISION, profile="release", checkpoint=True,
                      platform=label, target=target, binary_sha256=sha(body), controller="bh.ll", modules=modules))
    files.update({label + "/IR.json": raw, label + "/functions.tsv": b"table",
                  label + "/core-functions.tsv": b"table"})
    main = modules[0]
    stats = dict(manifest_sha256=sha(raw), sha256=sha(label.encode()), modules=len(modules),
                 controller_sha256=main["sha256"], controller_bytes=main["bytes"], definitions=2,
                 declarations=1, llvm=gate.platform.LLVM, triple=triple)
    row = dict(label=label, target=target, exit=0, elapsed_us=1, sha256=sha(body), bytes=len(body),
               llvm_ir=stats, image_override=None, **native(label, body))
    result = dict(modules=2, indexed=3, indexes={m["path"]: m["definitions"] for m in modules},
                  binary_sha256=sha(body), primary_sha256=main["sha256"], verified=True,
                  ir_bytes=sum(m["bytes"] for m in modules),
                  provider_markers=dict(endpoints=6, local=list(markers), test_markers=False))
    return row, body, files, result


class Preview(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")))
        self.enterContext(patch.object(verify_release, "verify", side_effect=AssertionError("Unexpected LLVM")))
        self.root, self.capture, self.dist = (self.tmp / s for s in ("tree", "capture", "dist"))
        self.dist.mkdir()
        self.enterContext(patch.object(gate, "ROOT", self.root))
        self.enterContext(patch.object(package, "inspect_native", native))
        self.enterContext(patch.object(examples, "inspect_native", native))
        self.lab = self.root / gate.SERIES
        self.image, self.guest = guest()
        self.files = source(self.image)
        for name, data in self.files.items():
            put(self.root / name, data)
        inputs = gate.input_files()
        for name, data in inputs.items():
            if name != "scripts/smoke.sh":
                put(self.capture / "src" / name, data)
        self.inputs = put(self.lab / "inputs.json.gz", gzip.compress(encode(dict(controller=REVISION,
                          source={k: v.decode() for k, v in inputs.items()})), mtime=0))
        self.identity, self.checker = package.check_fingerprint(inputs, self.image, True)
        self.header = dict(schema="bolt.build/1", revision=REVISION, checkpoint=True,
                           tools=TOOLS, host_tools="private-per-capture")
        self.rows, self.bodies, self.ir_files, self.targets = {}, {}, {}, {}
        for label, target in gate.TARGETS.items():
            row, body, files, result = platform(label, self.identity, self.image)
            self.rows[label], self.bodies[label], self.targets[label] = row, body, result
            self.ir_files.update(files)
            put(self.lab / "ir" / (label + ".json"), files[label + "/IR.json"])
            put(self.capture / "bin" / target / ("bh.exe" if label.startswith("windows") else "bh"), body)
            if not label.startswith("macos"):
                put(self.lab / "platforms" / (label + ".txt"),
                    smoke(label, sha(body), self.files["scripts/smoke.sh"]))
        self.trace = jsonl([self.header, *self.rows.values()])
        self.builds = put(self.lab / "platforms/builds.jsonl", self.trace)
        put(self.capture / "builds.jsonl", self.trace)
        put(self.capture / "revision", REVISION.encode())
        self.binary = self.capture / "bin" / gate.TARGETS[gate.LINUX] / "bh"
        self.items = {k: v for k, v in self.bodies.items() if not k.startswith("macos")}
        self.items["macos-universal"] = package.universal(self.bodies)
        self.metadata = dict(schema="bolt.distribution/1", version=gate.VERSION, build_revision=REVISION,
                             source_revision=SOURCE, checkpoint=True, checker_source=self.identity,
                             checker=self.checker, signing=gate.SIGNING, platform_evidence=gate.PLATFORMS,
                             guest_image=self.image, executables={k: gate.executable_meta(v) for k, v in self.items.items()})

    def package(self):
        self.files["BUILD.json"] = encode(self.metadata)
        for path in self.lab.rglob("*"):
            if path.is_file():
                self.files[path.relative_to(self.root).as_posix()] = path.read_bytes()
        with redirect_stdout(io.StringIO()):
            for target in examples.PACKAGES:
                members = self.files | {name: self.items[key] for name, key in examples.binaries(target, "bh").items()}
                package.make_archive(self.dist, gate.TITLE + "-" + target, members, 1700000000,
                                     examples.suffix(target) == ".zip")
        put(self.dist / (gate.TITLE + "-linux-guest.tar.gz"), self.guest)
        self.llvm = self.dist / "ir.zip"
        with zipfile.ZipFile(self.llvm, "x") as zipped:
            entries = dict(self.ir_files)
            entries.update({"README.txt": b"sample", "builds.jsonl": self.trace, "THIRD_PARTY_NOTICES.txt": b"sample"})
            for name, data in entries.items():
                zipped.writestr(package_ir.zip_entry(name), data)
        hashes = {p.name: sha(p.read_bytes()) for p in self.dist.iterdir()}
        self.sums = put(self.dist / "SHA256SUMS", "".join(f"{v}  {k}\n" for k, v in hashes.items()).encode())
        receipt = dict(schema="bolt.llvm.readback/1", build=REVISION, source=SOURCE, version=gate.VERSION,
                       checker=self.checker, checker_source=self.identity, ir_zip_sha256=hashes[self.llvm.name],
                       cli_zip_sha256=hashes[gate.TITLE + "-all.zip"], verifier="LLVMVerifyModule",
                       compiler=TOOLS["compiler"], llvm=gate.platform.LLVM, targets=self.targets,
                       total_modules=12, total_ir_bytes=sum(t["ir_bytes"] for t in self.targets.values()),
                       total_indexed=18)
        self.readback = put(self.tmp / "readback.json", encode(receipt))
        return dict(dist=self.dist, llvm=self.llvm, readback=self.readback)

    def test_platform_and_archive_replay_without_execution(self):
        options = self.package()
        report = gate.audit(self.lab, capture=self.capture, binary=self.binary, **options)
        self.assertFalse(report["production_ready"])
        self.assertFalse(report["publisher_authenticated"])
        self.assertFalse(report["live_comparison"])
        self.assertEqual(set(report["checked"]), {"binary", "capture", "dist", "guest", "llvm", "build", "inputs"})
        self.assertEqual(report["checked"]["llvm"]["modules"], 12)
        self.assertFalse(report["checked"]["llvm"]["verifier_rerun"])
        self.assertEqual(len(report["checked"]["dist"]["archives"]), 8)
        smoke = {k: (v["smoke"] or {}).get("profile") for k, v in report["platform_records"]["targets"].items()}
        self.assertEqual(smoke[gate.LINUX], "native")
        self.assertTrue(all(smoke[k] == "compatibility only" for k in compat.IMAGES))
        self.assertIsNone(smoke["macos-arm64"])
        self.assertIn("Production gates remain open", gate.render(report))

    def test_records_only_with_explicit_inputs_and_independent_pin(self):
        separate = self.inputs.rename(self.tmp / "saved.gz")
        partial = gate.audit(self.lab)
        self.assertEqual(partial["checked"], {})
        self.assertIn("dist", partial["not_checked"])
        with self.assertRaisesRegex(ValueError, "Missing requested checks"):
            gate.audit(self.lab, required=["dist", "inputs"])
        output = io.StringIO()
        with redirect_stdout(output):
            gate.main(["--records", str(self.lab), "--inputs", str(separate), "--require", "inputs", "--json"])
        result = parse(output.getvalue())
        stamp = result["evidence_sha256"]
        self.assertEqual(gate.audit(self.lab, inputs=separate, expect=stamp), result)
        with self.assertRaisesRegex(ValueError, "supplied evidence pin"):
            gate.audit(self.lab, expect=stamp)
        original = self.root / "src/contract.rs"
        original.write_bytes(original.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "Archived controller"):
            gate.audit(self.lab, inputs=separate)

    def test_wrong_target_missing_slice_and_ambiguous_records(self):
        rows = list(self.rows.values())
        for changed in (jsonl([self.header, *rows[:-1]]),
                        jsonl([dict(self.header, checkpoint=1), *rows]),
                        jsonl([self.header, dict(rows[0], target=rows[1]["target"]), *rows[1:]]),
                        jsonl([self.header, dict(rows[0], exit=False), *rows[1:]]),
                        jsonl([self.header, dict(rows[0], image_override="test"), *rows[1:]]),
                        self.trace.replace(b'"exit":0', b'"exit":1,"exit":0')):
            with self.subTest(size=len(changed)), self.assertRaises(ValueError):
                self.builds.write_bytes(changed)
                gate.audit(self.lab)

    def test_cannot_invent_a_native_host_or_relabel_a_compatibility_run(self):
        path = self.lab / "platforms/linux-arm64.txt"
        original = path.read_bytes()
        path.write_bytes(original.replace(b"compatibility only", b"native"))
        with self.assertRaises(ValueError):
            gate.audit(self.lab)
        path.write_bytes(original)
        put(path.with_name("macos-arm64.txt"), original)
        with self.assertRaisesRegex(ValueError, "smoke inventory"):
            gate.audit(self.lab)

    def test_controller_or_target_metadata_drift_is_rejected(self):
        self.binary.write_bytes(self.binary.read_bytes() + b"x")
        for kwargs in (dict(binary=self.binary), dict(capture=self.capture)):
            with self.subTest(key=next(iter(kwargs))), self.assertRaises(ValueError):
                gate.audit(self.lab, **kwargs)
        proof = self.lab / "ir/windows-arm64.json"
        proof.write_bytes(proof.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "manifest"):
            gate.audit(self.lab)

    def test_unsigned_metadata_and_byte_matching(self):
        build = put(self.tmp / "BUILD.json", encode(self.metadata))
        self.assertFalse(gate.audit(self.lab, build=build)["checked"]["build"]["macos_bytes_checked"])
        for change in (dict(signing="signed"), dict(checkpoint=1), dict(build_revision=SOURCE),
                       dict(guest_image="other"), dict(checker="c" * 64), dict(production_ready=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                build.write_bytes(encode(dict(self.metadata, **change)))
                gate.audit(self.lab, build=build)
        build.write_bytes(encode(self.metadata) + b"\n")
        self.package()
        with self.assertRaisesRegex(ValueError, "Standalone BUILD"):
            gate.audit(self.lab, build=build, dist=self.dist)

    def test_guest_and_archive_checksums_are_required(self):
        self.package()
        original = self.sums.read_bytes()
        self.sums.write_bytes(original + original.splitlines(keepends=True)[0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            gate.audit(self.lab, dist=self.dist)
        self.sums.write_bytes(original)
        path = self.dist / (gate.TITLE + "-linux-guest.tar.gz")
        path.write_bytes(path.read_bytes() + b"x")
        with self.assertRaisesRegex(ValueError, "guest archive checksum"):
            gate.audit(self.lab, dist=self.dist)

    def test_rehashed_sibling_with_different_common_contents(self):
        self.package()
        title = gate.TITLE + "-source"
        old = (self.dist / (title + ".zip")).rename(self.tmp / "saved.zip")
        files = self.files | {"README.md": b"altered"}
        with redirect_stdout(io.StringIO()):
            path = package.make_archive(self.dist, title, files, 1700000000, True)
        self.sums.write_bytes(self.sums.read_bytes().replace(
            sha(old.read_bytes()).encode(), sha(path.read_bytes()).encode()))
        with self.assertRaisesRegex(ValueError, "Shared files differ"):
            gate.audit(self.lab, dist=self.dist)

    def test_pair_only_the_exact_llvm_and_controller_archives(self):
        options = self.package()
        with self.assertRaisesRegex(ValueError, "Pair"):
            gate.audit(self.lab, readback=self.readback)
        original = parse(self.readback.read_bytes())
        for change in (dict(cli_zip_sha256="0" * 64), dict(source=REVISION), dict(total_modules=11),
                       dict(total_indexed=17), dict(ir_zip_sha256="0" * 64)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "LLVM readback"):
                self.readback.write_bytes(encode(dict(original, **change)))
                gate.audit(self.lab, **options)
        original["targets"][gate.LINUX]["verified"] = 1
        self.readback.write_bytes(encode(original))
        with self.assertRaisesRegex(ValueError, "LLVM readback"):
            gate.audit(self.lab, **options)

    def test_resume_checks_controller_and_full_population(self):
        import test_recovery10 as resume

        def wrapped(row):
            return encode(dict(row, sha256=resume.b.digest(row)))

        path = self.tmp / "recovery.json"
        example = resume.fixture(smoke=False)
        path.write_bytes(wrapped(example))
        with self.assertRaisesRegex(ValueError, "recovery executable"):
            gate.audit(self.lab, recovery=path)
        build = dict(sha256=sha(self.bodies[gate.LINUX]), version="bh " + gate.VERSION, revision=REVISION)
        with patch.object(resume.b, "BUILD", build):
            example["protocol"]["build"] = build
            path.write_bytes(wrapped(example))
            result = gate.audit(self.lab, recovery=path)["checked"]["recovery"]
            self.assertEqual((result["trials"], result["turns"], result["sessions"]), (100, 5000, 10000))
            self.assertEqual(result["p95_below_target"], dict(page=True, prompt=True))
            path.write_bytes(wrapped(resume.fixture()))
            with self.assertRaises((AssertionError, ValueError)):
                gate.audit(self.lab, recovery=path)
            path.write_bytes(encode(dict(example, sha256="a" * 64)))
            with self.assertRaisesRegex(ValueError, "Damaged recovery"):
                gate.audit(self.lab, recovery=path)
        self.assertTrue(gate.investigations(dict(recovery=dict(p95_below_target=dict(page=False)))))

    def test_missing_guest_requires_positive_control_and_retained_prompt(self):
        result = dict(operations=["inspect", "run"], exit=2, local_control=True, source_unchanged=True,
                      draft_retained=True, fallback=False, verified=False, attempts=0, script_exits=[], recovered=True)
        record = dict(schema="bolt.sandbox-absence/1", host="Linux", machine="x86_64", kernel="test",
                      binary=sha(self.bodies[gate.LINUX]), checker=self.checker, inference=False, guest=False,
                      driver=sha((SCRIPTS / "check_sandbox_absence.py").read_bytes()),
                      fixture=sha((SCRIPTS / "check_sandbox.py").read_bytes()), absence=result)
        path = put(self.tmp / "absence.json", encode(record))
        self.assertEqual(gate.audit(self.lab, absence=path)["checked"]["absence"]["exit"], 2)
        for delta in (dict(exit=0), dict(fallback=True), dict(operations=["inspect"]), dict(local_control=False),
                      dict(attempts=1), dict(script_exits=[0]), dict(draft_retained=False), dict(recovered=False)):
            path.write_bytes(encode(dict(record, absence=dict(result, **delta))))
            with self.subTest(change=delta), self.assertRaisesRegex(ValueError, "missing guest"):
                gate.audit(self.lab, absence=path)

    def test_permission_walk_is_complete_connected_and_makes_no_cache_claim(self):
        put(gate.ROOT / "formal/check_permissions_runtime.py", b"test driver")
        changes = "rr ry yr rs sr rf fy yy ys sy yf fs ss sf ff fr".split()
        matrix = dict(transitions=changes, generations=17, requests=55, stable_envelopes=1,
                      cache_reporting="unavailable")
        record = dict(schema="bolt.permissions-test/2", binary=sha(self.bodies[gate.LINUX]), inference=False,
                      script=sha((gate.ROOT / "formal/check_permissions_runtime.py").read_bytes()),
                      matrix=matrix, prior_span="expired", late_reply="blocked",
                      child="stopped on downgrade and regrant, exit 6, no retry")
        path = put(self.tmp / "permissions.json", encode(record))
        checked = gate.audit(self.lab, permissions=path)["checked"]
        self.assertEqual(checked["permissions"]["transitions"], 16)
        for delta in (dict(transitions=changes[:-1]), dict(transitions=sorted(changes)),
                      dict(transitions=changes + ["rr"]), dict(stable_envelopes=2), dict(cache_reporting="100%")):
            path.write_bytes(encode(dict(record, matrix=dict(matrix, **delta))))
            with self.subTest(change=delta), self.assertRaisesRegex(ValueError, "permission"):
                gate.audit(self.lab, permissions=path)

    def test_sandbox_runs_are_required_on_this_guest_and_build(self):
        def run(name, edits, exits):
            return dict(case=name, guest_profile="linux-amd64/qemu-checkpoint/1", image=self.image,
                        private_edits=edits, changed_files=2 if edits else 0, attempts=len(exits),
                        script_exits=exits, verified=False, host_changes=False, exit=5)

        rows = [run("Test both carried changes", 0, [0]), run("Test both", 1, [0]),
                run("Test both script failure", 0, [7]), run("Test both JavaScript files", 1, [0, 0])]
        export = dict(files=2, manifest=True, preview_seal=True, unchanged=True, stale_refused=True)
        example = dict(schema="bolt.sandbox-check/1", host="Linux", machine="x86_64", kernel="test",
                       inference=False, binary=sha(self.bodies[gate.LINUX]), checker=self.checker,
                       driver=sha((SCRIPTS / "check_sandbox.py").read_bytes()), tasks=42, synthetic_decisions=113,
                       status_by_exit={"0": 16, "2": 11, "5": 15}, guest=True, guest_runs=rows, export=export)
        path = put(self.tmp / "sandbox.json", encode(example))
        checked = gate.audit(self.lab, sandbox=path, required=("sandbox",))["checked"]["sandbox"]
        self.assertEqual((checked["guest_runs"], checked["tasks"], checked["export_files"]), (5, 42, 2))
        changes = [dict(driver="b" * 64), dict(binary="f" * 64), dict(checker="e" * 64), dict(inference=True),
                   dict(synthetic_decisions=107), dict(tasks=41), dict(guest=False, guest_runs=[]),
                   dict(guest_runs=rows[1:]), dict(guest_runs=rows[::-1]), dict(export=dict(export, stale_refused=False)),
                   dict(guest_runs=[*rows[:2], dict(rows[2], script_exits=[0]), rows[-1]])]
        for field in (dict(image="unpinned"), dict(verified=True), dict(host_changes=True), dict(changed_files=1),
                      dict(script_exits=[0]), dict(attempts=True), dict(exit=0)):
            changes.append(dict(guest_runs=[*rows[:-1], dict(rows[-1], **field)]))
        for delta in changes:
            with self.subTest(change=delta), self.assertRaisesRegex(ValueError, "sandboxed guest"):
                path.write_bytes(encode(dict(example, **delta)))
                gate.audit(self.lab, sandbox=path)

    def test_release_host_and_upgrade_bind_both_binary_and_checker(self):
        u = gate.upgrade
        host = dict(schema="bolt.host-check/1", host="Linux", machine="x86_64", os_release="test",
                    binary_sha256=sha(self.bodies[gate.LINUX]), bh_version=gate.VERSION, bh_target=gate.LINUX,
                    passed=audit_addons.HOST, scope="local CLI and text contracts only", inference=False, guest=False)
        path = put(self.tmp / "host.json", encode(host))
        evidence = {}
        for side in ("forward.", "rollback."):
            for grade, word in (("verified", b"Gray"), ("partial", b"Silver")):
                tag = side + grade
                evidence[tag] = dict(status=grade, base_sha256=sha(u.pretty([u.manifest(u.ORIGINAL)])),
                                     patch_sha256=sha(u.diff(word)), receipt_sha256=sha(tag.encode()),
                                     seal=sha((tag + ".seal").encode()), **u.expect_patch(word))

        def receipt(checker):
            old = u.historical()[1]["alpha8_checker"]
            return u.report(sha(self.bodies[gate.LINUX]), self.binary.stat().st_size, self.builds,
                            dict(checker=old, contract=u.contract_id(old)),
                            dict(checker=checker, contract=u.contract_id(checker)),
                            evidence, u.expected_outcomes())

        upgrade = put(self.tmp / "upgrade.json", encode(receipt(self.checker)))
        checked = gate.audit(self.lab, host=path, upgrade=upgrade)["checked"]
        self.assertEqual(checked["upgrade"]["exports"], 4)
        self.assertEqual(checked["host"]["checks"], len(host["passed"]))
        upgrade.write_bytes(encode(receipt("7" * 64)))
        with self.assertRaisesRegex(ValueError, "different build or checker"):
            gate.audit(self.lab, upgrade=upgrade)
        for delta in (dict(inference=True), dict(machine="arm64"), dict(passed=[]), dict(os_release="other")):
            with self.subTest(change=delta), self.assertRaisesRegex(ValueError, "native host check"):
                path.write_bytes(encode(dict(host, **delta)))
                gate.audit(self.lab, host=path)

    def test_real_cli_auditor_rejects_a_different_checker(self):
        import test_cli10_report as cli
        release = gate.records(self.lab)
        root = self.tmp / "comparison"
        with patch.object(cli.simulation, "CANDIDATE", release.linux):
            cli.synthetic_study(root, self.checker)
        path = root / gate.SERIES / "cli"
        result = gate.audit(self.lab, cli=path)
        self.assertTrue(result["checked"]["cli"]["scripted_providers"])
        self.assertEqual(result["checked"]["cli"]["rounds"], 100)
        self.assertFalse(result["live_comparison"])
        with self.assertRaisesRegex(ValueError, "unrelated CLI study"):
            from dataclasses import replace
            gate.cli_check(replace(release, checker="0" * 64), path, None)

    def test_typing_requires_the_full_plan_and_release_executable(self):
        import test_bench_typing10 as fixtures
        typing = fixtures.b
        release = gate.records(self.lab)
        n, sizes = 100, list(typing.SIZES)
        rows = [dict(trial=i, size=s, order=order, arms={arm: fixtures.sample(arm) for arm in order})
                for i, s, order in typing.schedule(sizes, n)]
        host = dict(arch="x86_64", linux="test", cpu="simulated", managed_policy=False)
        ids = dict(control=typing.CONTROL_SHA256, candidate=release.linux["sha256"])
        data = dict(schema=typing.SCHEMA, driver=typing.digest(typing.HERE), before=host, after=host,
                    sha256=ids, samples=rows, plan=typing.parameters(n, sizes), summary=typing.summarize(rows, sizes, n))

        def signed(row):
            return encode(dict(row, checksum=sha(typing.encode(row).encode())))

        result = gate.typing_check(release, signed(data))
        self.assertEqual(result["pairs_per_size"], 100)
        self.assertEqual(set(result["candidate"]), set(sizes))
        for change in (dict(sha256=dict(ids, candidate="b" * 64)), dict(plan=typing.parameters(99, sizes)),
                       dict(samples=rows[:-1]), dict(after=dict(host, managed_policy=True)), dict(summary={})):
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                gate.typing_check(release, signed(dict(data, **change)))

    def test_reject_historical_pty_data_even_for_the_same_semantic_version(self):
        root = SCRIPTS.parent / "evidence"
        for name, file in (("residency", root / "development/residency/debug.jsonl"),
                           ("typing", root / "alpha10/terminal/typing.json")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                gate.audit(self.lab, **{name: file})

    def test_flood_requires_full_rows_release_machine_binary_and_replays_guards(self):
        import test_flood_chat as fixture
        release = gate.records(self.lab)
        identity = dict(binary=release.linux["sha256"], machine="x86_64")
        path = self.lab / "flood.jsonl"
        rows = fixture.recording("full")
        rows[0].update(identity)
        put(path, fixture.pack(rows))
        series = gate.audit(self.lab, flood=path, required=("flood",))["checked"]["flood"]
        self.assertEqual((series["samples"], series["mib_per_trial"], series["frame_bytes"]), (100, 500, 2048))
        self.assertEqual(series["flags"], [])
        self.assertEqual(series["intervals_ns"]["key_to_echo"]["n"], 100)
        rows[-2]["idle"]["fds"] += 1
        seen = set()
        checks = [(row, fixture.f.check_row(row, i, 500, seen)) for i, row in enumerate(rows[1:-1])]
        rows[-1]["summary"] = fixture.f.summary(checks, 100)
        put(path, fixture.pack(rows))
        warning, = gate.audit(self.lab, flood=path)["investigations"]
        self.assertIn("retained_descriptors", warning)
        for updates in (dict(machine="aarch64"), dict(binary="1"*64), dict(profile="smoke"),
                        dict(mib=32), dict(cycles=99)):
            with self.subTest(change=updates), self.assertRaises(ValueError):
                gate.flood_check(release, fixture.pack([dict(rows[0], **updates), *rows[1:]]))
        smoke = fixture.recording("smoke")
        smoke[0].update(identity)
        with self.assertRaises(ValueError):
            gate.flood_check(release, fixture.pack(smoke))

    def test_terminal_churn_requires_quiescence_and_distinguishes_a_short_paced_run(self):
        release = gate.records(self.lab)
        head = dict(schema="bolt.terminal-churn/1", script=check_churn.PAGED, binary=release.linux["sha256"],
                    cycles=100, machine="x86_64", size_mib=4, pages=3, warmups=5, interval_ms=0, page_bytes=12288)
        reply = [sha(bytes([i])) for i in range(3)]
        count = dict(Rss=100, Pss=64, Pss_Anon=16, Pss_File=48, Pss_Shmem=0, SwapPss=0,
                     threads=1, fds=4, approx_hwm_kib=100)

        def burst(n, every_ms):
            warm = dict(event="warm", sessions=n, source=check_churn.source_hash(4), reply=reply,
                        initial=[count] * n, warm=[count] * n)
            steps = [dict(event="prompt", sessions=n, processes=[count] * n, reply=reply, round=i, elapsed_ns=10,
                          at_ns=i * (every_ms * 1000000 + 20)) for i in range(1, 101)]
            last = dict(event="summary", sessions=n, pss_last_kib=n*64, pss_warm_kib=n*64, prompt_pss_peak_kib=n*64,
                        max_fd_delta=0, pss_growth_kib=[0]*n, fds_growth=[0]*n, threads_growth=[0]*n,
                        approx_process_hwm_kib=[100]*n, duration_ns=steps[-1]["at_ns"]+10,
                        latency_ns=check_churn.distribution([10]*100))
            return [warm, *steps, last]

        data = [head, *burst(1, 0), *burst(10, 0)]
        self.assertEqual(gate.churn_check(release, jsonl(data), False)["sessions"], [1, 10])
        short = jsonl([dict(head, interval_ms=1000), *burst(10, 1000)])
        self.assertFalse(gate.churn_check(release, short, True)["planned_48_hours"])
        with self.assertRaises(ValueError):
            gate.churn_check(release, short, False)
        with self.assertRaises(ValueError):
            gate.churn_check(release, jsonl(data[:-1]), False)
        data[-1]["fds_growth"][0] = 1
        with self.assertRaisesRegex(ValueError, "quiescent growth"):
            gate.churn_check(release, jsonl(data), False)

    def test_fresh_welcome_protocols_and_archive_separation(self):
        from bench_typing10 import CONTROL_SHA256
        import test_bench_welcome10 as test
        bench = test.bench
        release = gate.records(self.lab)
        for continuous in (False, True):
            with self.subTest(continuous=continuous), tempfile.TemporaryDirectory(dir=self.tmp) as folder:
                path = test.Welcome10().capture(Path(folder), continuous)
                head, *rows, end = map(parse, path.read_bytes().splitlines())
                head.update(cycles=100, binaries=dict(control=CONTROL_SHA256, trial=release.linux["sha256"]))
                end.update(binaries=head["binaries"])
                samples = {(r["arm"], r["form"]): r for r in rows}
                pairs = [dict(samples[arm, form], cycle=cycle, copy=copy)
                         for cycle, form, arm, copy in bench.order(100, 1)]
                path.write_bytes(jsonl([head, *pairs, end]))
                name = "continuous" if continuous else "welcome"
                result = gate.observation(release, name, path, None)
                self.assertEqual(result["pairs_per_form"], 100)
                self.assertEqual(result["metric"], "elapsed_ns" if continuous else "start_ns")
                self.assertEqual(set(result["candidate"]), {"bh", "chat", "tui"})
                head["schema"] = bench.HISTORICAL[int(continuous)]
                path.write_bytes(jsonl([head, *pairs, end]))
                with self.assertRaisesRegex(ValueError, "Wrong welcome"):
                    gate.observation(release, name, path, None)

    def test_release_residency_checks_driver_binding_and_flags_slow_prompts(self):
        import bench_terminal_residency as b
        from test_bench_welcome import counters
        release = gate.records(self.lab)
        header = dict(schema=b.SCHEMA, profile="release", cycles=100, pty=[24, 90], started_ns=1,
                      warm_reads=b.WARMUPS, warm_launches=1, command=b.VIEW, arch="x86_64", kernel="test",
                      python="test", file_bytes=b.ROWS*b.ROW_BYTES, source_sha256=sha(b.fixture()),
                      binary=release.linux["sha256"], binary_bytes=release.linux["bytes"], scripts=b.drivers())
        opening = dict(prompt_ns=10_000_000, key_ns=1, memory=counters(None), version=gate.VERSION,
                       banner_sha256="a"*64)
        rows = [dict(opening, event="launch", index=i, close_ns=1) for i in range(101)]
        rows.append(dict(opening, event="session", grant_ns=1))
        read = dict(memory=counters(None), key_ns=1, read_ns=1, rchar_delta=4*gate.MIB)
        rows.extend(dict(read, index=i, event="read", revision="1"*12, excerpt_sha256=sha(b.expected("1"*12)))
                    for i in range(1 - b.WARMUPS, 101))
        rows.append(dict(read, event="changed", revision="2"*12, excerpt_sha256=sha(b.expected("2"*12, True))))
        last = dict(event="closed", restored=102, scratch_removed=True, close_ns=1, duration_ns=2_000_000_000)

        def replay():
            data = b"".join(map(b.encode, [header, *rows]))
            body = data + b.encode(dict(last, records_sha256=sha(data + b.encode(last))))
            return gate.audit(self.lab, residency=put(self.tmp / "sample.jsonl", body))

        result = replay()
        self.assertEqual(result["checked"]["residency"]["max_100_read_growth_kib"], 0)
        self.assertEqual(len(result["investigations"]), 1)
        header["scripts"]["check_chat.py"] = "f"*64
        with self.assertRaisesRegex(ValueError, "Wrong release"):
            replay()

    def test_selected_evidence_must_agree_with_the_same_packaged_path(self):
        path = put(self.lab / "offline/host.json", b"{}")
        self.package()
        row = dict(schema="bolt.host-check/1", host="Linux", machine="x86_64", os_release="test",
                   binary_sha256=sha(self.bodies[gate.LINUX]), bh_version=gate.VERSION, bh_target=gate.LINUX,
                   passed=audit_addons.HOST, scope="local CLI and text contracts only", inference=False, guest=False)
        path.write_bytes(encode(row))
        with self.assertRaisesRegex(ValueError, "Packaged observation differs"):
            gate.audit(self.lab, host=path, dist=self.dist)

    def test_replaced_sibling_after_checksum_is_rejected(self):
        self.package()
        original = package.check_guest
        archive = self.dist / (gate.TITLE + "-source.zip")

        def replace(path, image):
            result = original(path, image)
            put(self.tmp / "replacement", archive.read_bytes()).replace(archive)
            return result

        with patch.object(package, "check_guest", replace), self.assertRaisesRegex(ValueError, "Distribution changed"):
            gate.audit(self.lab, dist=self.dist)

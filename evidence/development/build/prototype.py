"""Prototype a smaller compiler dependency graph in private Git snapshots."""
import hashlib, json, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
base=Path.cwd()
sys.path.insert(0, str(base/"scripts"))
from bench_build import capture, build_env, contents, command, record, require, unique_size
from package import check_binary_source

LIB="crates/bolt-core"
MODS={"chat/editor":"editor", "chat/editor/frame":"editor/frame", "chat/terminal":"terminal",
      "provider/projection":"projection", "source/disclosure":"disclosure",
      "source/disclosure/markers_x86":"disclosure/markers_x86", "source/disclosure/words_x86":"disclosure/words_x86",
      "problem":"problem"}

def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file(): path.chmod(0o600)
    path.write_text(data)

def patch(path, *edits):
    data=path.read_text()
    for a,b in edits:
        assert a in data, a
        data=data.replace(a,b)
    put(path,data)

def transform(root):
    target=root/LIB
    assert not target.exists()
    put(target/"Cargo.toml",'''[package]
name = "bolt-core"
version = "0.1.0"
edition = "2024"
rust-version = "1.91"
publish = false
description = "Bolt text handling, terminal input and source display policy"

[dependencies]
hex = "0.4"
memchr = "2.8"
serde = { version = "1", features = ["derive", "rc"] }
serde_json = "1"
sha2 = "0.10"
unicode-width = { version = "=0.2.2", default-features = false }
unicode-segmentation = "=1.12.0"

[target.'cfg(unix)'.dependencies]
libc = "0.2"

[target.'cfg(windows)'.dependencies]
windows-sys = { version = "0.61", features = ["Win32_System_Console", "Win32_System_Threading"] }
''')
    put(target/"src/lib.rs",'''//! Low-level text and terminal processing shared by the Bolt controller.
//! No provider, project execution or persistence dependencies.
mod disclosure;
pub mod editor;
pub mod problem;
pub mod projection;
pub mod terminal;

pub use disclosure::{Screen, safe_text};

/// Largest complete source file in a selected workspace, in bytes.
pub const FILE_CAP: usize = 128 * 1024;
''')
    for a,b in MODS.items():
        src=root/f"src/{a}.rs"
        data=src.read_text()
        if b=="editor":
            data=data.replace("crate::source::safe_text", "crate::safe_text")
        if b=="terminal":
            data=data.replace("pub(crate) ","pub ").replace("pub(super) ","pub ")
        if b=="disclosure":
            data=data.replace("pub(crate) ","pub ")
        put(target/f"src/{b}.rs",data)
        src.unlink()
    patch(root/"Cargo.toml",('[package]', '''[workspace]
members = ["crates/bolt-core"]
default-members = [".", "crates/bolt-core"]
resolver = "3"

[package]'''),
          ('''unicode-width = { version = "=0.2.2", default-features = false }
unicode-segmentation = "=1.12.0"''','''bolt-core = { path = "crates/bolt-core" }'''))
    for path,pairs in {
       "src/main.rs":[("mod problem;", "use bolt_core::problem;")],
       "src/source.rs":[("mod disclosure;\n",""),("pub(crate) use disclosure::Screen;\npub use disclosure::safe_text;","pub(crate) use bolt_core::Screen;\npub use bolt_core::{FILE_CAP, safe_text};"),("pub const FILE_CAP: usize = 128 * 1024;\n","")],
       "src/source/scan.rs":[("disclosure::Screen::default()", "Screen::default()")],
       "src/chat.rs":[("mod editor;", "use bolt_core::editor;"),("pub(crate) mod terminal;", "pub(crate) use bolt_core::terminal;")],
       "src/provider.rs":[("pub mod projection;", "pub use bolt_core::projection;")],
    }.items():patch(root/path,*pairs)
    build=(root/"build.rs").read_text()
    names=[k for k in contents(root) if k.startswith(("src/","crates/")) or
           k in ("Cargo.toml","Cargo.lock","build.rs","guest/suite.py","guest/suite.mjs",
               "tests/fixtures/lanes/acceptance.json","tests/fixtures/lanes/graph.py","tests/fixtures/lanes/correct.patch")]
    a,b=build.index('    "Cargo.lock"'),build.index("];",build.index('    "Cargo.lock"'))
    put(root/"build.rs",build[:a]+''.join('    "'+k+'",\n' for k in sorted(names))+build[b:])
    (root/"Cargo.lock").chmod(0o600)
    subprocess.run(['cargo','metadata','--format-version','1','--offline'],env=build_env("stock",root.parent/"meta"),
                   cwd=root,stdout=subprocess.DEVNULL,check=True)

def identity(root):
    h=hashlib.sha256()
    names=re.findall(r'^    "([^"]+)",$',(root/"build.rs").read_text(),re.M)
    assert len(names)>70
    def field(value):
        h.update(len(value).to_bytes(8,'little'))
        h.update(value)
    field(b"bolt.checker.sources/1")
    for k in names:
        field(k.encode())
        field((root/k).read_bytes())
    return h.hexdigest()

def sha(data):
    return hashlib.sha256(data).hexdigest()

TEST='''
#[test]
fn bolt_edit_probe() {
    assert_eq!(Status::Partial.title(), std::env::var("BH_PROBE_TITLE").unwrap());
}
'''

def invoke(root, env, arm, phase, index, goal):
    target=Path(env["CARGO_TARGET_DIR"])
    test=(goal=="test")
    selector=(["--lib","-p","bolt-core"] if test and arm=="core" else ["--bin","bh"])
    argv=["cargo",goal,*selector,"--profile","quick","--offline","--locked","--message-format=json","-j","4"]
    if test:
        argv+=["--","--test-threads=4"]
        if arm=="mono":
            argv+=["problem::bolt_edit_probe","source::disclosure::","chat::editor::","chat::terminal::","provider::projection::"]
    start=time.perf_counter_ns()
    obj=subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, timeout=1200)
    elapsed=time.perf_counter_ns()-start
    lines=obj.stdout.splitlines()
    messages=[json.loads(l) for l in lines if l.startswith("{")]
    if obj.returncode:
        for m in messages:
            if m["reason"]=="compiler-message":
                print(m["message"]["rendered"][:570])
        print(obj.stderr[-900:],obj.stdout[-550:])
        raise RuntimeError("Cargo failed")
    assert messages[-1]=={"reason":"build-finished","success":True}
    artifacts=[m for m in messages if m["reason"]=="compiler-artifact"]
    executables=[m for m in artifacts if m.get('executable')]
    exe,=executables
    assert exe["profile"]["debug_assertions"] and exe["profile"]["overflow_checks"]
    assert bool(exe['profile']['test'])==test
    assert exe['fresh']==(phase=='unchanged')
    compiled=[m for m in artifacts if not m["fresh"]]
    deps=[m for m in compiled if not m["package_id"].startswith("path+")]
    if phase!='initial':assert not deps
    file=Path(exe["executable"])
    result=dict(arm=arm,goal=goal,phase=phase,index=index,wall_ns=elapsed,cargo=len(compiled),dependencies=len(deps),
                fresh=exe['fresh'],target_bytes=unique_size(target),executable_bytes=file.stat().st_size)
    if test:
        names=sorted(re.sub('^(source|chat|provider)::','',k) for k in re.findall(r"^test ([a-zA-Z0-9_:]+) \.\.\. ok$",obj.stdout,re.M))
        assert "problem::bolt_edit_probe" in names and len(names)>20 and len(names)==len(set(names))
        assert any(x.startswith(f"test result: ok. {len(names)} passed; 0 failed; 0 ignored;") for x in lines)
        result.update(passed=names)
    else:
        data=file.read_bytes()
        fp=identity(root)
        check_binary_source(data,fp)
        assert env["BH_PROBE_TITLE"].encode() in data
        result.update(binary=sha(data),identity=fp,version=subprocess.check_output([file,"--version"],env=env,text=True).strip())
    print(arm,goal,phase,index,round(elapsed/1e9,3),len(compiled),len(deps),len(result.get("passed",[])),flush=True)
    return result

def main():
    if not __debug__:
        raise SystemExit("Use the regular interpreter with all trial checks enabled.")
    # Only run on temporary copies of an explicitly trusted local Bolt revision.
    ref,work,out,n,selector=sys.argv[1:]
    rev=command("git","rev-parse","--verify","--end-of-options",ref+"^{commit}")
    with tempfile.TemporaryDirectory(dir=work,prefix="component-") as tmp,Path(out).open("x") as f:
        inputs={}
        arms=selector.split(",")
        assert set(arms)<={"core","mono"} and len(set(arms))==len(arms) and 1<=int(n)<=10
        for arm in arms:
            folder=Path(tmp)/arm
            folder.mkdir()
            source=capture(rev,folder)
            if arm=="core":transform(source)
            leaf=source/(LIB+"/src/problem.rs" if arm=="core" else "src/problem.rs")
            inputs[arm]=(source,leaf,leaf.read_text(),build_env("quick",folder/"target"))
        record(f,dict(schema="bolt.component/1",revision=rev,cargo=command("cargo","-V"),rustc=command("rustc","-vV"),
                      checker_inputs={arm:identity(state[0]) for arm,state in inputs.items()},
                      jobs=4,arms=arms,edits=int(n),driver=sha(Path(__file__).read_bytes())))
        inventory=None
        serial=0
        for goal in ("test","build"):
            for pos,phase in enumerate(["initial","unchanged"]+["edit"]*int(n)):
                if phase!="unchanged":serial+=1
                title=f"Incomplete evidence {serial:03d}"
                for arm in (arms if pos%2==0 else arms[::-1]):
                    root,leaf,template,env=inputs[arm]
                    if phase!="unchanged":
                        body=template.replace("Incomplete evidence",title)+(TEST if goal=="test" else "")
                        put(leaf,body)
                    run=invoke(root,dict(env,BH_PROBE_TITLE=title),arm,phase,max(0,pos-1),goal)
                    if goal=="test":
                        if inventory is None:inventory=run["passed"]
                        assert inventory==run["passed"]
                    record(f,run)
                    os.fsync(f.fileno())
        record(f,dict(complete=True))
if __name__=="__main__":
    main()

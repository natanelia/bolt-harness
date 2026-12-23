"""Small, deterministic UTF-8 workloads. No project discovery or execution."""
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import time

from compare import environment, reading_fixture, sha, tree
from measure_cli import fixture, require

PATTERN = "x + 111 + 69.5"
HIT = "support/module59.ts"
LINE = 112
LINE_BYTES = b"export const value111 = (x: number) => x + 111 + 69.5;\n"
NAMES = ("search", "reads", "large")
N = 100
SEED = 5165


def inputs(folder, name):
    project = folder/name
    if name=="search":
        fixture(project,context=True)
        # This file is outside the original Bolt source selection.
        (project/"checks.json").rename(folder/"checks.json")
        files = ["label.ts"]+[f"support/module{i:02}.ts" for i in range(60)]
    elif name=="reads":
        reading_fixture(project)
        files = [f"input{i}.ts" for i in range(9)]
    else:
        require(name=="large","Unknown data set")
        project.mkdir()
        body = b"".join(f"export const value{i:04} = {i};".ljust(63).encode()+b"\n" for i in range(2048))
        require(len(body)==131072,"Large file shape")
        (project/"large.ts").write_bytes(body)
        files = ["large.ts"]
    bodies = {p:(project/p).read_bytes() for p in files}
    size = sum(map(len,bodies.values()))
    require(size==dict(search=369651,reads=99000,large=131072)[name],"Wrong byte count")
    require(len(files)==len(tree(project)),"Unexpected project entry")
    if name=="search":
        require(sum(b.count(PATTERN.encode()) for b in bodies.values())==1 and
                bodies[HIT].splitlines(True)[LINE-1]==LINE_BYTES,"Wrong hit")
        target = LINE_BYTES
    else:
        target = b"".join(bodies.values())
    return project, bodies, target


def identity(bodies, target):
    files = {p:hashlib.sha256(b).hexdigest() for p,b in bodies.items()}
    return dict(files=len(files),source_bytes=sum(map(len,bodies.values())),
                contents=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest(),
                output_bytes=len(target),expected=hashlib.sha256(target).hexdigest())


def clean_env(home):
    return dict(PATH="/usr/local/bin:/usr/bin:/bin",HOME=str(home),LANG="C",LC_ALL="C",
                GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null",GIT_CEILING_DIRECTORIES=str(home.parent),
                NO_COLOR="1")


def header(group, workloads, files):
    cpu = Path("/proc/cpuinfo").read_text()
    return dict(schema="bolt.search/1",group=group,trials=N,seed=SEED,
                inputs={name:identity(b,t) for name,(_,b,t) in workloads.items()},
                source={p.name:sha(p) for p in [Path(__file__),*files]},
                host=dict(os=platform.system(),arch=platform.machine(),kernel=platform.release(),
                          model=next(l.split(":",1)[1].strip() for l in cpu.splitlines() if l.startswith("model name")),
                          quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),python=platform.python_version()),
                start=environment())


def describe(exe,env):
    p = Path(shutil.which(str(exe))).resolve()
    v = subprocess.check_output([p,"--version"],env=env,text=True,timeout=10).splitlines()[0]
    return dict(version=v,sha256=sha(p))


def record(f, row):
    f.write(json.dumps(row,sort_keys=True,separators=(",",":"))+"\n")
    f.flush()


def timed_call(argv,cwd,env):
    start=time.monotonic_ns()
    answer = subprocess.run(argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=10)
    elapsed = time.monotonic_ns()-start
    require(answer.returncode==0 and not answer.stderr,f"Tool failed: {argv[0]} {answer.stderr[:280]!r}")
    return elapsed,answer.stdout

"""Observe a sealed Python module. Expected values stay in the Rust controller."""
import importlib
import json
import os
import resource
import sys

if os.getuid() != 65534 or resource.getrlimit(resource.RLIMIT_NOFILE)[0] != 64:
    sys.exit(125)

with open("/task.json", encoding="utf-8") as f:
    request = json.load(f)

# Keep ordinary project logging out of the framed channel. The child is
# untrusted. The supervisor bounds and frames the one result the host reads.
output = os.dup(1)
# PID 1 already opened fd 2 on /dev/null while privileged.
os.dup2(2, 1)
os.chdir("/src")
sys.path.insert(0, "/src")


def fail(error):
    line = getattr(error, "lineno", None)
    tb = error.__traceback__
    while tb:
        if tb.tb_frame.f_code.co_filename.startswith("/src/"):
            line = tb.tb_lineno
        tb = tb.tb_next
    return {"error": type(error).__name__, "line": line, "rows": []}


def observe():
    name = request["entry"].removesuffix(".py").replace("/", ".")
    module = importlib.import_module(name)
    if os.path.realpath(module.__file__) != "/src/" + request["entry"]:
        raise ImportError()
    fn = getattr(module, request["function"])
    if not callable(fn):
        raise TypeError()
    rows = []
    for i, args in enumerate(request["inputs"]):
        try:
            value = fn(*args)
            row = {"id": i, "kind": "return", "value": value}
        except Exception as error:
            row = {"id": i, "kind": "throw", "value": type(error).__name__}
        row["after"] = args
        # Freeze each observation before a subsequent invocation can alter it.
        rows.append(json.loads(json.dumps(row, allow_nan=False)))
    return {"error": None, "line": None, "rows": rows}


try:
    result = observe()
except BaseException as error:
    result = fail(error)
body = json.dumps(result, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
with os.fdopen(output, "wb") as stream:
    stream.write(body)

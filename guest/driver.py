"""Guest-side observation only. No expected outputs or verdicts here."""
import json
import os
import sys
import resource

with open("/task.json", encoding="utf-8") as f:
    task = json.load(f)
if os.getuid() != 65534 or resource.getrlimit(resource.RLIMIT_NOFILE)[0] != 64:
    sys.exit(125)

namespace = {}
try:
    exec(compile(task["source"], "graph.py", "exec"), namespace)
    fn = namespace["remove_links"]
except BaseException:
    sys.exit(20)
rows = []
for case in task["cases"]:
    links = case["links"]
    removed = set(case["removed"])
    try:
        result = fn(links, removed)
    except BaseException:
        sys.exit(21)
    rows.append({"id": case["id"], "output": result, "previous": links})
sys.stdout.write(json.dumps(rows, ensure_ascii=True, separators=(",", ":"), allow_nan=False))

#!/usr/bin/env python3
"""Run bench_churn unmodified. Classify a failed synthetic page check after failure only."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_churn as driver


def classify(block, excerpt, size):
    return dict(reply_bytes=len(block), reply_hash=hashlib.sha256(block).hexdigest(),
                expected_excerpt_count=block.count(excerpt),
                expected_size=f"{size} bytes".encode() in block,
                omissions=b"0 omitted" in block,
                checked=b"live, rechecked" in block,
                has_next=b"next page of this revision" in block,
                admission=b"MiB of admission capacity" in block,
                cancelled=b"Cancelled." in block)


def detail(exc):
    report = {"schema":"bolt.churn-failure/1", "exception":type(exc).__name__}
    point = exc.__traceback__
    while point:
        code = point.tb_frame.f_code
        local = point.tb_frame.f_locals
        if code is driver.workload.__code__:
            report.update(round=local.get("i") if "started" in local else None, sessions=local["sessions"])
        if code is driver.rounds.__code__ and str(exc) == "Wrong page or changed read semantics":
            report.update(page=local["i"] + 1, reply=classify(local["block"], local["excerpt"],
                                                             local["expected_size"]))
        point = point.tb_next
    for key in ("current", "max", "events"):
        try:
            report[key] = Path("/sys/fs/cgroup/memory." + key).read_text().strip()
        except OSError:
            report[key] = None
    return report


if __name__ == "__main__":
    try:
        driver.main()
    except Exception as event:
        print(json.dumps(detail(event), separators=(",", ":")), file=sys.stderr, flush=True)
        raise

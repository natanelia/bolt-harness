#!/usr/bin/env python3
"""Linux diagnostic. Count the packaged CLI's calls on two synthetic trees, ignoring timings."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from bench_find_all import targets
from bench_lookups import fixture
from compare import require
from search_fixtures import clean_env


def run(exe):
    with exe.open("rb") as src:
        require(hashlib.file_digest(src, "sha256").hexdigest() ==
                "d12e78683e241dd3fddfec77b4e6a18f39e59f68c93c24e01d0997180823bcbf",
                "Expected the Linux x86-64 alpha.7 executable.")
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for count in (1, 128):
            folder = root / str(count)
            folder.mkdir()
            fixture(64, count, folder)
            trace = root / f"summary-{count}.txt"
            command = ["/usr/bin/strace", "-c", "-qq", "-f", "-o", str(trace),
                       exe, "--json", "--no-history", "--state", str(root / "state"),
                       "search", "--context", ".", *targets(64, count)]
            task = subprocess.run(command, cwd=folder, env=clean_env(root),
                                  capture_output=True, timeout=10)
            require(task.returncode == 0, "Cannot collect counts for this CLI with strace.")
            result = json.loads(task.stdout)["result"]
            require(result["files"] == count and result["bytes"] == 65536
                    and result["omitted"] == 0
                    and [t["matches"] for t in result["results"]] == [1, 1, 0, 1],
                    "Unexpected scan result.")
            print(count)
            for line in trace.read_text().splitlines():
                cols = line.split()
                if len(cols) >= 5 and cols[3].isdigit():
                    print(cols[-1], cols[3])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bh", type=Path)
    run(cli.parse_args().bh.resolve(strict=True))

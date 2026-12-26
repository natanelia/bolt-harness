"""Use the reviewed alpha.9 builds and client identities in the offline CLI report."""
import stat

import audit_addons
import bench_cli
import check_alpha9
from audit_offline import load
from check_alpha7 import match_clients
from compare import require

LAB = check_alpha9.LAB
VERSION = check_alpha9.VERSION
FILES = ("commands", "terminal", "pss", "read-task", "edit-task", "mcp")


def audit():
    """Validate the Linux target and the client inventory. report() audits the five timing files."""
    reviewed = check_alpha9.audit()
    require(reviewed["version"] == VERSION, "Wrong maintenance release")
    builds = reviewed["targets"]
    linux = builds[check_alpha9.NATIVE]
    folder = LAB / "cli"
    require(all(stat.S_ISDIR(p.lstat().st_mode) for p in (LAB, folder))
            and all(stat.S_ISREG((folder / (name + ".jsonl")).lstat().st_mode) for name in FILES),
            "Expected regular CLI observations")

    # The MCP oracle pins all five clients and the Pi runtime, including its installed tree.
    # The existing join verifies that those exact builds also ran the command trials.
    path = folder / "mcp.jsonl"
    rows = load(path, lines=True)
    expected = audit_addons.quickstart(linux["sha256"], version=VERSION)
    require(bench_cli.encode(rows) == bench_cli.encode(expected), "Changed MCP clients or outcomes")
    match_clients(folder / "commands.jsonl", path)
    return dict(revision=reviewed["build_revision"], mcp_verified=True), builds

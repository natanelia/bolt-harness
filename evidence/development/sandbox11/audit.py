"""Audit the scope and identities in the two development captures using their source revisions."""
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
BIN = "d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9"
GUARD = "9f3f260087d5dd035aae19f0d977e54aa08936cc333831c16bd62cdc361207ba"
BASE = "465020359aa7704d47baab37ea74a0ff70cc36f4"
MOVED = "4f7eaf1c73e23bf7042007b18a983ab5791e2b6b"


def capture(name, binary, driver):
    data = json.loads((HERE/(name+".json")).read_text())
    revision = BASE if binary == BIN else MOVED
    body = subprocess.check_output(["git", "show", f"{revision}:{driver}.py"],
                                   cwd=HERE, timeout=5, env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
    assert data["binary"] == binary and data["inference"] is False
    assert data.get("driver", data.get("script")) == sha256(body).hexdigest()
    return data


def audit():
    guest = capture("guest", BIN, "scripts/check_sandbox")
    guard = capture("guard", GUARD, "scripts/check_sandbox")
    assert guest["guest"] is True and guard["guest"] is False and not guard["guest_runs"]
    assert guest["tasks"] == 42 and guest["synthetic_decisions"] == 113
    assert guest["status_by_exit"] == {"0":16, "2":11, "5":15}
    assert guard["tasks"] == 38 and guard["synthetic_decisions"] == 94
    assert guard["status_by_exit"] == {"0":16, "2":11, "5":11}
    assert guard["export"] == guest["export"] == dict(files=2, manifest=True, preview_seal=True,
                                                     stale_refused=True, unchanged=True)
    assert [x["script_exits"] for x in guest["guest_runs"]] == [[0], [0], [7], [0,0]]
    for row in guest["guest_runs"]:
        assert row["guest_profile"] == "linux-amd64/qemu-checkpoint/1"
        assert row["exit"] == 5 and row["host_changes"] is False and row["verified"] is False
    one = capture("selection", BIN, "scripts/check_sandbox_refs")
    two = capture("selected-after", GUARD, "scripts/check_sandbox_refs")
    assert dict(one, binary=GUARD) == two and not two["host_changes"]
    assert [one[k] for k in ("stale", "refused", "decisions", "private_edits")] == [1,13,10,1]
    grants = capture("permissions", GUARD, "formal/check_permissions_runtime")
    matrix = grants["matrix"]
    assert sorted(matrix["transitions"]) == sorted(a+b for a,b in product("rysf", repeat=2))
    assert matrix["requests"] == 55 and matrix["stable_envelopes"] == 1
    assert matrix["cache_reporting"] == "unavailable"
    assert grants["prior_span"] == "expired" and grants["late_reply"] == "blocked"
    project = capture("project", BIN, "scripts/check_chat_goal")
    assert project["linux_guest"] == [dict(status="answered", runs=0), dict(status="verified", runs=2)]
    saves = json.loads((HERE/"saves.json").read_text())
    assert [e["status"] for e in saves] == ["partial"]*3+["verified"]
    assert all(e["seal"] == "matched" and e["changed_identity"] == "rejected" and
               e["interruptions"] == 15 and e["late_stops"] == 2 for e in saves)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    audit()
    print("Both captures agree on selection. Four guest tasks were partial. All 16 permission pairs ran.")

"""Read published fixtures and reject altered receipt projections. No trial is run."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checkout_pair as driver


def rejected(fn):
    try:
        fn()
    except ValueError:
        return
    raise ValueError("Accepted a deliberately inconsistent projection")


def exercise():
    ref = driver.repair.audit_report(driver.release.REPAIR, driver.BINARY)
    expected = driver.repair.oracle(driver.repair.inputs())
    driver.require(list(driver.order(2)) == [(0, "per_check"), (0, "per_task"),
                                            (1, "per_task"), (1, "per_check")], "Wrong pair order")
    for intent in driver.KINDS:
        for arm in driver.ARMS:
            r = deepcopy(ref[intent])
            plan = dict(event="plan", task=r["task"], intent=intent, base=r["base"], checker=r["checker"],
                        selection=r["scope"], limits=deepcopy(r["limits"]), contract=dict(id=r["contract"]))
            if intent == "fix":
                plan["addons"] = r["addons"]
                plan["local"] = dict(r["local"])
                del plan["local"]["fixture"]
                if arm == "per_task":
                    plan["launcher"] = driver.LABEL
                    plan["limits"]["task_launcher"] = r["limits"]["task_launcher"] = True
            rows = [plan, *[dict(task=r["task"], operation="evidence", data=r[k]) for k in ("before", "after")],
                    dict(task=r["task"], receipt=r, status="verified", exit=0)]

            def apply():
                return driver.result(rows, intent, arm, expected, r["limits"]["policy_id"], ref)

            driver.require(apply() == r, "Changed source receipt")
            original = plan["limits"]
            plan["limits"] = dict(original, task_launcher=arm != "per_task")
            rejected(apply)
            plan["limits"] = original
            r["after"]["passed"] = 3
            rejected(apply)
            print(intent, arm, "receipt projection and two rejection controls passed")

    for arm in driver.ARMS:
        folder = driver.ROOT / ("evidence/development/task-launchers/repairs/0-repair-" + arm)
        rows, trace, recovery = [driver.events.stream(folder, k, None) for k in ("run", "explain", "recover")]
        r = rows[-1]["receipt"]
        grades = [row["data"] for row in rows if row.get("operation") == "evidence"]
        driver.pairs.check_trace(r, trace, recovery, arm, grades)
        print(arm, "original historical launcher and recovery checks passed")


if __name__ == "__main__":
    exercise()

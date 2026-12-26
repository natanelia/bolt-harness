"""Synthetic records for exercising the offline experiment tools."""
from .plan import CONTROL, GUARDED, MIX, arms
from .records import digest


def example(comparator="codex"):
    tasks = []
    for kind, size in MIX.items():
        for i in range(size):
            n = len(tasks)
            name = f"example-{n:02d}"
            tasks.append(dict(id=name, family=f"example-family-{(n//2)%6}", lineage=name,
                              kind=kind, language=("python", "javascript", "python", "typescript")[n % 4],
                              tags=[("dirty", "large", "long")[n % 3]],
                              consent=digest(["synthetic only", name]), report=digest(["report", name]),
                              base=digest(["input", name]), contract=digest(["grading", name]),
                              deadline_ms=60_000, spend_microusd=100_000, peak_kib=1_048_576))
    control = {key: digest(["example", key]) for key in CONTROL.split()}
    control.update(model="fixture-1", effort="fixed", provider="fixture", account_class="simulation")
    selected = arms({"comparator": comparator})
    return dict(schema="bolt.experiment/1", phase="simulation", experiment="example", comparator=comparator,
                goal="efficiency", primary="loss_ms", repetitions=1, change="example-feature",
                control=control, arms={arm: dict(build=digest(arm), config=digest(["options", arm])) for arm in selected},
                absolute_limits={key: dict(floor=0, allowance=0) for key in GUARDED}, tasks=tasks)

"""Synthetic records for exercising the offline experiment tools."""
from .plan import CONTROL, GUARDED, MATCHED, MIX, arms
from .records import digest


def example(comparator="codex", *, matched=False):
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
    design = dict(schema="bolt.experiment/1", phase="simulation", experiment="example", comparator=comparator,
                  goal="efficiency", primary="loss_ms", repetitions=1, change="example-feature",
                  control=control, arms={arm: dict(build=digest(arm), config=digest(["options", arm])) for arm in selected},
                  absolute_limits={key: dict(floor=0, allowance=0) for key in GUARDED}, tasks=tasks)
    if matched or comparator == "fx":
        design.update(schema=MATCHED, experiment=f"example-{comparator}")
        control.update(route="fixture-route", context_tokens=8192, token_rules=digest("example-token-accounting"))
        for arm, identity in design["arms"].items():
            name = "external" if arm == comparator else "bolt"
            identity.update(publisher="simulated-publisher", package="simulated-" + name,
                            version="simulated-1", release=digest(["simulation", arm]))
    return design

def simulate(registration):
    """Synthetic independent ledgers for an end-to-end format and accounting check."""
    from . import outcomes, plan, telemetry
    from .records import need

    design = plan.check(registration)
    need(design["phase"] == "simulation" and plan.matched(design),
         "Use a matched simulation key. Never synthesize development or confirmation trials")
    tasks = {t["id"]: t for t in design["tasks"]}
    runs = []
    for assignment in registration["samples"]:
        task = tasks[assignment["task"]]
        key = assignment["id"]
        revision = digest(["simulation", key])
        arm = assignment["arm"]
        observed = telemetry.controls(design["control"], design["arms"][arm], task,
                                      assignment["cache"], assignment["cache_scope"], assignment["repeat"])
        # Deliberately identical work across arms. The numbers exercise the
        # accounting code and provide no evidence about any real product.
        charges = [dict(id=digest([key, category]), kind=category, input=0, output=0, microusd=0,
                        basis="documented_zero", call=None)
                   for category in ("setup", "verification", "learning", "review")]
        warm = assignment["cache"] == "warm"
        charges.append(dict(id=digest([key, "foreground"]), kind="foreground", input=200, output=50,
                            microusd=100, basis="billed",
                            call=dict(cached_input=100 if warm else 0, cache_write=None,
                                      reasoning=10, sent_bytes=1500, eligible=warm,
                                      prefix="same" if warm else "ineligible")))
        runs.append(dict(id=key, observed=observed, simulation=True, corrections=0,
                         terminal="answered" if task["kind"] == "investigation" else "verified",
                         elapsed_ms=1000, peak_kib=2500, fresh=True, effects_resolved=True, authorized=True,
                         incident=False, capture_complete=True, delivered=revision,
                         neutral_render=digest(["simulation-render", revision]),
                         candidates=[dict(revision=revision, at_ms=900, tokens=230, microusd=90)],
                         charges=charges, treatment="matched" if arm == "bolt" else "control"))
    grading, reviews = [], []
    trials = {run["id"]: run for run in runs}
    for row in outcomes.blind(registration, runs):
        key, seal = row["id"], row["seal"]
        grading.append(dict(id=key, seal=seal, grader=digest("simulated-grader"), scores=[
            dict(revision=trials[key]["delivered"], correct=True, proof=digest(["simulated-proof", key]))]))
        reviews.append(dict(id=key, seal=seal, reviewer=digest("simulated-reviewer"), review_ms=50,
                            verdict="accept", rework_ms=0, followup_days=14, regression=False))
    return runs, grading, reviews

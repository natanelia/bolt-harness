"""Freeze a development or confirmation sample without executing the tasks."""
import collections
import itertools
import random
import secrets

from .records import digest, fingerprint, identifier, integer, need, obj

EXTERNAL = {"codex": "Codex", "pi": "Pi", "agy": "Antigravity", "claude": "Claude Code"}
BOLT_ARMS = ("bolt_minimal", "bolt")
ARMS = ("codex", *BOLT_ARMS)  # Original order for registrations without a comparator.
CACHES = ("cold", "warm", "no_reuse")
MIX = {"bug": 8, "feature": 4, "refactor": 4, "investigation": 4, "weak": 4}
METRICS = ("cost", "tokens", "loss_ms", "review_ms", "peak_kib")
GUARDED = METRICS + ("p95_ms",)
MEASURES = ("quality", *GUARDED)
CATEGORIES = ("python", "javascript", "typescript")
CONTROL = "model effort provider account_class prices rights runner judge environment"
PLAN_KEYS = "schema experiment phase primary goal repetitions change control arms tasks absolute_limits"
TASK_KEYS = "id family lineage language kind tags consent report base contract deadline_ms spend_microusd peak_kib"
MAX_RUNS = 12_960


def comparator(design):
    name = design.get("comparator", "codex")
    need(isinstance(name, str) and name in EXTERNAL, "Unknown external comparator")
    return name


def arms(design):
    return (comparator(design), *BOLT_ARMS)


def comparisons(design):
    return [(control, key) for control in arms(design)[:-1] for key in MEASURES]


def task_set(tasks, phase):
    n = len(tasks) if isinstance(tasks, list) else 0
    need(n >= 24 and n % 24 == 0 and (phase != "development" or n == 24),
         "Use 24 development tasks and balanced blocks of 24 for confirmation")
    ids, families, lineages, tags = set(), set(), set(), set()
    mix, langs = collections.Counter(), collections.Counter()
    for row in tasks:
        obj(row, TASK_KEYS, "task")
        key = identifier(row["id"], "task")
        need(key not in ids, "A task was selected twice")
        ids.add(key)
        families.add(identifier(row["family"], "repository family"))
        lineage = identifier(row["lineage"], "issue lineage")
        need(lineage not in lineages, "Repeated issue lineage")
        lineages.add(lineage)
        need(isinstance(row["kind"], str) and row["kind"] in MIX and row["language"] in CATEGORIES, "Invalid issue type or language")
        mix[row["kind"]] += 1
        langs[row["language"]] += 1
        flags = row["tags"]
        need(isinstance(flags, list) and all(t in ("dirty", "large", "long") for t in flags)
             and len(flags) == len(set(flags)), "Invalid workload tag")
        tags.update(flags)
        for field in ("consent", "report", "base", "contract"):
            fingerprint(row[field], field)
        integer(row["deadline_ms"], "deadline", 1, 86_400_000)
        integer(row["spend_microusd"], "spend limit")
        integer(row["peak_kib"], "workload peak limit", 1)
    need(len(families) >= 6, "Select at least six unrelated repository families")
    need(mix == {k: v * (n // 24) for k, v in MIX.items()}, "Wrong task mix")
    need(langs["python"] == n // 2, "Balance Python and TS/JS tasks")
    need(tags == {"dirty", "large", "long"}, "Include dirty, large and long-running tasks")
    return families, lineages


def validate(plan):
    extra = " comparator" if isinstance(plan, dict) and "comparator" in plan else ""
    obj(plan, PLAN_KEYS + extra, "experiment")
    need(plan["schema"] == "bolt.experiment/1", "Unsupported experiment")
    identifier(plan["experiment"], "experiment")
    need(plan["phase"] in ("simulation", "development", "confirmation"), "Unknown phase")
    need(plan["primary"] in METRICS + ("quality",), "Unknown primary metric")
    need(plan["goal"] in ("quality", "efficiency", "tenfold") and
         (plan["primary"] == "quality") == (plan["goal"] == "quality"), "Goal and primary metric disagree")
    need(plan["goal"] != "tenfold" or plan["primary"] in ("loss_ms", "cost", "tokens"),
         "A tenfold target requires end-to-end time, tokens or cost")
    integer(plan["repetitions"], "repetitions", 1, 100)
    identifier(plan["change"], "one change under test")
    obj(plan["control"], CONTROL, "controls")
    for field, value in plan["control"].items():
        if field in ("model", "effort", "provider", "account_class"):
            identifier(value, field)
        else:
            fingerprint(value, field)
    selected = arms(plan)
    obj(plan["arms"], " ".join(selected), "arm")
    for entry in plan["arms"].values():
        obj(entry, "build config", "arm identity")
        fingerprint(entry["build"], "arm build")
        fingerprint(entry["config"], "arm settings")
    need(len({digest(a) for a in plan["arms"].values()}) == len(selected), "Duplicate arm identity")
    obj(plan["absolute_limits"], " ".join(GUARDED), "near-zero thresholds")
    for limit in plan["absolute_limits"].values():
        obj(limit, "floor allowance", "metric limit")
        integer(limit["floor"], "near-zero floor")
        integer(limit["allowance"], "absolute allowance")
    task_set(plan["tasks"], plan["phase"])
    need(len(plan["tasks"]) * plan["repetitions"] * len(CACHES) * len(selected) <= MAX_RUNS,
         "Split this study into smaller prespecified cohorts")


def separated(plan, prior):
    """Keep confirmation families and issues separate from earlier cohorts."""
    current = task_set(plan["tasks"], plan["phase"])
    for p in prior:
        validate(p)
        older = task_set(p["tasks"], p["phase"])
        need(not current[0].intersection(older[0]), "Repository family was exposed in a prior sample")
        need(not current[1].intersection(older[1]), "Issue lineage was exposed in a prior sample")
        need(plan["experiment"] != p["experiment"], "Reuse of an experiment identity")
    if plan["phase"] == "confirmation":
        need(any(p["phase"] == "development" and comparator(p) == comparator(plan) for p in prior),
             "Confirmation needs an earlier development sample with the same comparator")


def allocate(plan, seed):
    """Balance all six arm orders within each cache state and repetition."""
    rng = random.Random(int(seed, 16))
    tasks = [t["id"] for t in plan["tasks"]]
    orders = list(itertools.permutations(arms(plan))) * (len(tasks) // 6)
    prefix = (["bolt.assignment/2", plan["experiment"], comparator(plan)] if "comparator" in plan
              else ["bolt.assignment/1"])
    blocks = []
    for repeat in range(plan["repetitions"]):
        for state in CACHES:
            rng.shuffle(orders)
            blocks.extend((task, repeat + 1, state, order) for task, order in zip(tasks, orders))
    rng.shuffle(blocks)
    samples = []
    for task, repeat, state, order in blocks:
        for arm in order:
            # Only the private manifest has the assignment key. Each task,
            # arm, cache condition and repetition gets an isolated cache scope.
            token = digest([*prefix, seed, task, repeat, state, arm])
            samples.append(dict(id=token[:32], task=task, arm=arm, repeat=repeat,
                                cache=state, cache_scope=token[32:]))
    need(len({s["id"] for s in samples}) == len(samples) == len({s["cache_scope"] for s in samples}),
         "Nonunique sample IDs")
    return samples


def protocol(plan):
    """The exact arm keys bind the comparator, including legacy Codex studies."""
    return digest({key: plan[key] for key in ("primary", "goal", "repetitions", "change",
                                              "arms", "control", "absolute_limits")})


def check_comparator(forecast, pilot):
    # Only a legacy Codex registration can have produced an unlabelled forecast.
    legacy = "comparator" not in pilot
    need(forecast.get("comparator", "codex" if legacy else None) == comparator(pilot), "Pilot comparator differs")
    checks = forecast.get("checks")
    need(isinstance(checks, list) and all(isinstance(c, dict) for c in checks), "Invalid pilot comparisons")
    if not checks:
        need(forecast.get("required_families") is None, "Missing pilot comparisons")
        return
    need(forecast.get("comparison", "paired" if legacy else None) == "paired" and
         [(c.get("control"), c.get("key")) for c in checks] == comparisons(pilot),
         "Pilot comparisons differ from the registered arms and measures")


def register(plan, prior=(), forecast=None):
    validate(plan)
    for p in prior:
        check(p)
    separated(plan, [p["plan"] for p in prior])
    if forecast is not None:
        need(isinstance(forecast, dict) and plan["phase"] == "confirmation" and
             forecast.get("schema") == "bolt.analysis/1" and forecast.get("phase") == "development",
             "Confirm against an earlier development forecast")
        development = [p for p in prior if p["plan"]["phase"] == "development"
                       and p["identity"] == forecast.get("registration")]
        need(len(development) == 1 and forecast.get("protocol") == protocol(plan) == protocol(development[0]["plan"]),
             "The pilot or its controlled comparison changed")
        check_comparator(forecast, development[0]["plan"])
    seed = secrets.token_hex(32)
    samples = allocate(plan, seed)
    body = dict(schema="bolt.registration/1", plan=plan, seed=seed,
                predecessors=[p["identity"] for p in prior], samples=samples)
    if forecast is not None:
        body["forecast"] = digest(forecast)
    return dict(body, identity=digest(body))


def check(registration):
    expected = "schema plan seed predecessors samples identity"
    if isinstance(registration, dict) and "forecast" in registration:
        expected += " forecast"
        fingerprint(registration["forecast"], "power forecast")
    obj(registration, expected, "registration")
    need(registration["schema"] == "bolt.registration/1", "Unknown registration")
    plan = registration["plan"]
    validate(plan)
    need(plan["phase"] == "confirmation" or "forecast" not in registration, "Unexpected power forecast")
    seed = fingerprint(registration["seed"], "assignment seed")
    need(isinstance(registration["predecessors"], list), "Invalid predecessors")
    need(plan["phase"] != "confirmation" or registration["predecessors"], "Missing development reference")
    for entry in registration["predecessors"]:
        fingerprint(entry, "predecessor")
    need(registration["identity"] == digest({k: v for k, v in registration.items() if k != "identity"}),
         "Registration changed")
    need(digest(registration["samples"]) == digest(allocate(plan, seed)), "Assignments differ from the registered order")
    return plan

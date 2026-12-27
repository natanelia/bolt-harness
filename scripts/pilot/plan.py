"""Freeze a development or confirmation sample without executing the tasks."""
import collections
import itertools
import random
import secrets

from .records import digest, fingerprint, identifier, integer, need, obj

EXTERNAL = {"codex": "Codex", "pi": "Pi", "agy": "Antigravity", "claude": "Claude Code", "fx": "FX"}
MATCHED = "bolt.experiment/2"
MAX_STUDIES = 20
BOLT_ARMS = ("bolt_minimal", "bolt")
ARMS = ("codex", *BOLT_ARMS)  # Original order for registrations without a comparator.
CACHES = ("cold", "warm", "no_reuse")
MIX = {"bug": 8, "feature": 4, "refactor": 4, "investigation": 4, "weak": 4}
METRICS = ("cost", "tokens", "loss_ms", "review_ms", "peak_kib")
GUARDED = METRICS + ("p95_ms",)
MEASURES = ("quality", *GUARDED)
DECISIONS = len(MEASURES) * (len(ARMS) - 1)
DRAWS = 14_000
POWER = 0.80
METHOD = "paired-family-percentile/1"
CATEGORIES = ("python", "javascript", "typescript")
CONTROL = "model effort provider account_class prices rights runner judge environment"
MATCHED_CONTROL = CONTROL + " route context_tokens token_rules"
ARM_ID = "build config publisher package version release"
BUDGETS = ("deadline_ms", "spend_microusd", "peak_kib")
TRIAL_KEY = ("model", "effort", "provider", "route")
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


def matched(plan):
    return isinstance(plan, dict) and plan.get("schema") == MATCHED


def setting(key, value):
    if key in (*TRIAL_KEY, "account_class", "publisher", "package", "version"):
        identifier(value, key)
    elif key in (*BUDGETS, "context_tokens"):
        integer(value, key, 0 if key == "spend_microusd" else 1)
    else:
        fingerprint(value, key)


def validate(plan):
    exact = matched(plan)
    extra = " comparator" if exact or (isinstance(plan, dict) and "comparator" in plan) else ""
    obj(plan, PLAN_KEYS + extra, "experiment")
    need(exact or plan["schema"] == "bolt.experiment/1", "Unsupported experiment")
    need(exact or comparator(plan) != "fx", "FX requires a matched registration with explicit release identity")
    identifier(plan["experiment"], "experiment")
    need(plan["phase"] in ("simulation", "development", "confirmation"), "Unknown phase")
    need(plan["primary"] in METRICS + ("quality",), "Unknown primary metric")
    need(plan["goal"] in ("quality", "efficiency", "tenfold") and
         (plan["primary"] == "quality") == (plan["goal"] == "quality"), "Goal and primary metric disagree")
    need(plan["goal"] != "tenfold" or plan["primary"] in ("loss_ms", "cost", "tokens"),
         "A tenfold target requires end-to-end time, tokens or cost")
    integer(plan["repetitions"], "repetitions", 1, 100)
    identifier(plan["change"], "one change under test")
    obj(plan["control"], MATCHED_CONTROL if exact else CONTROL, "controls")
    for field, value in plan["control"].items():
        setting(field, value)
    task_set(plan["tasks"], plan["phase"])
    selected = arms(plan)
    obj(plan["arms"], " ".join(selected), "arm")
    for entry in plan["arms"].values():
        obj(entry, ARM_ID if exact else "build config", "arm identity")
        for field, value in entry.items():
            setting(field, value)
    if exact:
        products = [(plan["arms"][arm]["publisher"], plan["arms"][arm]["package"]) for arm in selected]
        need(products[0] != products[1] == products[2], "Identify the external product and both Bolt arms")
        identities = {(arm["build"], arm["config"]) for arm in plan["arms"].values()}
        need(len(identities) == len(selected), "Each arm needs its own build or settings")
        if plan["phase"] != "simulation":
            # A label alone is not enough to identify a product, especially FX.
            # The operator must independently verify the pinned release records.
            for identity in [plan["control"], *plan["arms"].values()]:
                for field in ("model", "provider", "route", "account_class", "publisher", "package", "version"):
                    if field in identity:
                        label = identity[field].lower()
                        need(label not in ("unknown", "latest", "simulation", "none", "unset", "placeholder")
                             and not label.startswith(("fixture", "example-", "simulated-")),
                             "Replace simulated or unresolved model and release identities")
            need(all(t["consent"] != digest(["synthetic only", t["id"]]) for t in plan["tasks"]),
                 "Replace simulation tasks with consented tasks")
    need(len({digest(a) for a in plan["arms"].values()}) == len(selected), "Duplicate arm identity")
    obj(plan["absolute_limits"], " ".join(GUARDED), "near-zero thresholds")
    for limit in plan["absolute_limits"].values():
        obj(limit, "floor allowance", "metric limit")
        integer(limit["floor"], "near-zero floor")
        integer(limit["allowance"], "absolute allowance")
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
    if matched(plan):
        prefix = ["bolt.assignment/3", plan["experiment"], protocol(plan)]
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
    fields = {key: plan[key] for key in ("primary", "goal", "repetitions", "change",
                                         "arms", "control", "absolute_limits")}
    return digest(["bolt.protocol/2", fields] if matched(plan) else fields)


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


def check_forecast(forecast, plan, prior, series):
    """Validate the forecast at registration and again before analysis."""
    need(isinstance(forecast, dict) and plan["phase"] == "confirmation" and
         forecast.get("schema") == "bolt.analysis/1" and forecast.get("phase") == "development",
         "Confirm against an earlier development forecast")
    development = [p for p in prior if p["plan"]["phase"] == "development"
                   and p["identity"] == forecast.get("registration")]
    need(len(development) == 1 and forecast.get("protocol") == protocol(plan) == protocol(development[0]["plan"]),
         "The pilot or its controlled comparison changed")
    check_comparator(forecast, development[0]["plan"])
    need(series == development[0].get("series") == forecast.get("series"),
         "The registered series of model comparisons changed")
    studies = len(series) if series else 1
    need(forecast.get("method") == METHOD and forecast.get("decisions") == DECISIONS * studies and
         forecast.get("one_sided_alpha") == 0.05 / (DECISIONS * studies) and
         forecast.get("power_target") == POWER and forecast.get("draws") == DRAWS * studies,
         "Incompatible power forecast")


def study(plan):
    return dict(protocol=protocol(plan), comparator=comparator(plan),
                **{k: plan["control"][k] for k in TRIAL_KEY})


def check_series(plan, series):
    """Register every intended harness × native-model comparison before assigning tasks."""
    need(isinstance(series, list) and 1 <= len(series) <= MAX_STUDIES, "Invalid comparison series size")
    keys, protocols = set(), []
    for member in series:
        obj(member, "protocol comparator " + " ".join(TRIAL_KEY), "registered comparison")
        for key in TRIAL_KEY:
            setting(key, member[key])
        protocols.append(fingerprint(member["protocol"], "comparison protocol"))
        keys.add((comparator(member), *(member[k] for k in TRIAL_KEY)))
    need(len(keys) == len(series) and protocols == sorted(set(protocols)), "Repeated or unordered comparison")
    need(study(plan) in series, "Missing registered model comparison")


def check_prior(plan, prior, series):
    for p in prior:
        check(p)
    need(len({p["identity"] for p in prior}) == len(prior), "Duplicate predecessor")
    separated(plan, [p["plan"] for p in prior])
    if series and plan["phase"] == "confirmation":
        # Hold out fresh families across *all* development studies, not only
        # the comparator whose confirmation is being registered now.
        exposed = {protocol(p["plan"]) for p in prior
                   if p["plan"]["phase"] == "development" and p.get("series") == series}
        need(exposed == {item["protocol"] for item in series}, "Supply every registered development study")


def register(plan, prior=(), forecast=None, *, also=()):
    validate(plan)
    need(not also or matched(plan), "Only matched registrations support multiple studies")
    series = None
    if matched(plan):
        need(len(also) < MAX_STUDIES, "Too many studies in one comparison series")
        for other in also:
            validate(other)
            need(matched(other) and other["phase"] == plan["phase"], "Use matched designs in the same phase")
        need(len({p["experiment"] for p in (plan, *also)}) == 1 + len(also), "Duplicate experiment identity")
        series = sorted(map(study, (plan, *also)), key=lambda row: row["protocol"])
        check_series(plan, series)
    check_prior(plan, prior, series)
    if forecast is not None:
        check_forecast(forecast, plan, prior, series)
    seed = secrets.token_hex(32)
    samples = allocate(plan, seed)
    body = dict(schema="bolt.registration/1", plan=plan, seed=seed,
                predecessors=[p["identity"] for p in prior], samples=samples)
    if series is not None:
        body["series"] = series
    if forecast is not None:
        body["forecast"] = digest(forecast)
    return dict(body, identity=digest(body))


def check(registration):
    expected = "schema plan seed predecessors samples identity"
    if isinstance(registration, dict) and matched(registration.get("plan")):
        expected += " series"
    if isinstance(registration, dict) and "forecast" in registration:
        expected += " forecast"
        fingerprint(registration["forecast"], "power forecast")
    obj(registration, expected, "registration")
    need(registration["schema"] == "bolt.registration/1", "Unknown registration")
    plan = registration["plan"]
    validate(plan)
    if matched(plan):
        check_series(plan, registration["series"])
    need(plan["phase"] == "confirmation" or "forecast" not in registration, "Unexpected power forecast")
    seed = fingerprint(registration["seed"], "assignment seed")
    need(isinstance(registration["predecessors"], list), "Invalid predecessors")
    need(plan["phase"] != "confirmation" or registration["predecessors"], "Missing development reference")
    for entry in registration["predecessors"]:
        fingerprint(entry, "predecessor")
    need(len(set(registration["predecessors"])) == len(registration["predecessors"]), "Duplicate predecessor")
    need(registration["identity"] == digest({k: v for k, v in registration.items() if k != "identity"}),
         "Registration changed")
    need(digest(registration["samples"]) == digest(allocate(plan, seed)), "Assignments differ from the registered order")
    return plan

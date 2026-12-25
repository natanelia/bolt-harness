use super::*;

fn files(source: &str) -> Files {
    Files::from([("cost.py".to_owned(), source.into())])
}

fn sealed() -> source::Scope {
    let root = tempfile::tempdir().unwrap();
    std::fs::write(root.path().join("cost.py"), "x + x").unwrap();
    let mut grant = source::Approval::default();
    grant.add("file", "cost.py").unwrap();
    source::Scope::seal(root.path(), &grant).unwrap().0
}

fn sample() -> Value {
    json!({
        "kind":"function", "entry":"cost.py", "function":"double", "purpose":"equivalence",
        "cases":[
            {"name":"zero", "args":[0], "before":0, "after":0},
            {"name":"positive", "args":[3], "before":6, "after":6}
        ],
        "structure":[
            {"name":"old expression", "path":"cost.py", "literal":"x + x", "before":1, "after":0},
            {"name":"new expression", "path":"cost.py", "literal":"x * 2", "before":0, "after":1}
        ]
    })
}

fn freeze(raw: Value) -> Result<Frozen> {
    let plan: Contract = serde_json::from_value(raw).unwrap();
    plan.validate(&files("x + x"))?;
    Ok(Frozen {
        path: None,
        answered: None,
        identity: "origin".into(),
        id: "fixture".into(),
        plan,
    })
}

fn body() -> ResponseBody {
    serde_json::from_value(json!({"rows":[
        {"id":0, "kind":"return", "value":0, "after":[0]},
        {"id":1, "kind":"return", "value":6, "after":[3]}
    ]}))
    .unwrap()
}

#[test]
fn repairs_and_features_need_both_types_of_behavior_independently_of_counts() {
    for purpose in ["feature", "repair"] {
        let mut raw = sample();
        raw["purpose"] = json!(purpose);
        assert!(freeze(raw.clone()).is_err());
        raw["cases"][0]["after"] = json!(9);
        let plan = freeze(raw.clone()).unwrap().plan;
        assert_eq!(plan.describe()["purpose"], purpose);
        raw["cases"][1]["after"] = json!(11);
        assert!(freeze(raw).is_err());
    }
    let mut original = sample();
    original.as_object_mut().unwrap().remove("structure");
    original.as_object_mut().unwrap().remove("purpose");
    original["cases"][0]["after"] = json!(1);
    let plan = freeze(original.clone()).unwrap().plan;
    assert_eq!(serde_json::to_value(&plan).unwrap(), original);
    assert_eq!(plan.describe()["purpose"], "repair");
    original["purpose"] = json!("performance");
    assert!(serde_json::from_value::<Contract>(original).is_err());
}

#[test]
fn equivalence_cannot_silently_change_behavior_or_accept_an_unrelated_edit() {
    for (key, value) in [
        ("/cases/1/after", json!(7)),
        ("/cases/1/args", json!([0])),
        ("/cases", json!([sample()["cases"][0]])),
        ("/structure", json!([])),
        (
            "/structure",
            json!([{"name":"same", "path":"cost.py","literal":"static","before":0,"after":0}]),
        ),
        ("/structure/0/name", json!("zero")),
        ("/structure/0/literal", json!("x * 2")),
        ("/structure/0/literal", json!("")),
        ("/structure/0/literal", json!("x".repeat(257))),
        ("/structure/0/path", json!("other.py")),
    ] {
        let mut raw = sample();
        *raw.pointer_mut(key).unwrap() = value;
        assert!(freeze(raw).is_err(), "{key}");
    }
    let mut raw = sample();
    raw["cases"] = Value::Array(
        (0..30)
            .map(|i| json!({"name": i.to_string(), "args":[i], "before":i, "after":i}))
            .collect(),
    );
    assert!(freeze(raw.clone()).is_ok());
    raw["cases"]
        .as_array_mut()
        .unwrap()
        .push(json!({"name":"extra","args":[50],"before":50,"after":50}));
    assert!(freeze(raw).is_err());
}

#[test]
fn guest_cannot_supply_missing_calls_or_host_rows() {
    let f = freeze(sample()).unwrap();
    let inputs = sealed();
    let request = serde_json::to_value(f.plan.request(0).unwrap()).unwrap();
    assert_eq!(
        request,
        json!({"entry":"cost.py","function":"double","inputs":[[0],[3]]})
    );
    let scope = f.plan.describe();
    assert_eq!(
        scope["structure"],
        json!(["old expression", "new expression"])
    );
    assert!(!scope.to_string().contains("x * 2"));
    for mutate in [
        |b: &mut ResponseBody| {
            b.rows.pop();
        },
        |b: &mut ResponseBody| {
            let mut extra = b.rows[0].clone();
            extra.id = 2;
            b.rows.push(extra);
        },
        |b: &mut ResponseBody| b.rows.swap(0, 1),
        |b: &mut ResponseBody| b.rows[1].id = 0,
        |b: &mut ResponseBody| b.line = Some(3),
        |b: &mut ResponseBody| b.error = Some("ImportError".into()),
    ] {
        let mut b = body();
        mutate(&mut b);
        assert!(
            f.evidence(
                "rev",
                f.structure("rev", &inputs, &files("x + x"), true).unwrap(),
                b
            )
            .is_err()
        );
    }
}

#[test]
fn replay_recomputes_host_counts_and_independently_grades_every_obligation() {
    let f = freeze(sample()).unwrap();
    let inputs = sealed();
    let base = files("x + x");
    let after = files("x * 2");
    let before = f
        .evidence(
            "base",
            f.structure("base", &inputs, &base, true).unwrap(),
            body(),
        )
        .unwrap();
    let before_grade = f.grade(&before, "base", true, None).unwrap();
    assert_eq!(before_grade.passed, 4);
    assert_eq!(before_grade.example["name"], "zero");
    let mut candidate = f
        .evidence(
            "next",
            f.structure("next", &inputs, &after, false).unwrap(),
            body(),
        )
        .unwrap();
    let grade = |e: &Evidence| f.grade(e, "next", false, Some(&before)).unwrap();
    assert_eq!(grade(&candidate).passed, 4);
    assert!(f.plan.host_rows_match(&inputs, &after, &candidate).unwrap());
    assert!(!f.plan.host_rows_match(&inputs, &base, &candidate).unwrap());
    assert!(f.grade(&before, "next", false, Some(&before)).is_err());
    let unrelated = f
        .evidence(
            "next",
            f.structure("next", &inputs, &files("x + x # original"), false)
                .unwrap(),
            body(),
        )
        .unwrap();
    assert_eq!(
        grade(&unrelated).failures,
        ["old expression", "new expression"]
    );
    candidate.observed.rows[1].value = json!(9);
    assert_eq!(grade(&candidate).failures, ["positive"]);
    assert_eq!(grade(&candidate).example["name"], "positive");
    candidate.observed.rows[1].value = json!(6);
    candidate.observed.rows[1].after.clear();
    assert_eq!(grade(&candidate).failures, ["positive"]);
    candidate.observed.rows[3].value = json!(0);
    assert!(!f.plan.host_rows_match(&inputs, &after, &candidate).unwrap());
    candidate.observed.rows.pop();
    assert!(!f.plan.host_rows_match(&inputs, &after, &candidate).unwrap());
    assert!(f.grade(&candidate, "next", false, Some(&before)).is_err());
}

#[test]
fn source_only_evidence_must_prove_a_mismatch_and_cannot_certify_behavior() {
    let f = freeze(sample()).unwrap();
    let scope = sealed();
    let bad = files("(x + x)");
    let measure = |content: &str, base| {
        f.structure("next", &scope, &files(content), base)
            .unwrap()
            .unwrap()
            .rejection()
    };
    assert!(measure("x * 2", false).is_none());
    assert!(measure("x + x", true).is_none());
    let wrong = measure("(x + x)", false).unwrap();
    let grade = f.grade(&wrong, "next", false, None).unwrap();
    assert_eq!(grade.failures, ["old expression", "new expression"]);
    assert_eq!(grade.not_run, ["zero", "positive"]);
    assert_eq!((grade.passed, grade.total, grade.skips), (0, 4, 0));
    assert_eq!(grade.example["actual"], 1);
    assert_eq!(grade.example["expected"], 0);
    assert!(f.plan.host_rows_match(&scope, &bad, &wrong).unwrap());
    assert!(
        !f.plan
            .host_rows_match(&scope, &files("x * 2"), &wrong)
            .unwrap()
    );
    // The very same observations match the baseline and cannot be a rejection.
    assert!(f.grade(&wrong, "next", true, None).is_err());
    assert!(f.grade(&wrong, "other", false, None).is_err());
    for corrupt in [
        |e: &mut Evidence| e.host_rejection = false,
        |e: &mut Evidence| {
            e.observed.rows.pop();
        },
        |e: &mut Evidence| e.observed.rows.swap(0, 1),
        |e: &mut Evidence| e.observed.rows[1].id = 2,
        |e: &mut Evidence| e.observed.rows[1].kind = "throw".into(),
        |e: &mut Evidence| e.observed.rows[0].after.push(json!(2)),
        |e: &mut Evidence| e.observed.rows[0].value = json!("1"),
        |e: &mut Evidence| e.observed.rows.extend(body().rows),
        |e: &mut Evidence| e.observed.line = Some(1),
        |e: &mut Evidence| e.contract = "other".into(),
    ] {
        let mut attempt = wrong.clone();
        corrupt(&mut attempt);
        assert!(f.grade(&attempt, "next", false, None).is_err());
    }
    assert!(f.evidence("next", None, body()).is_err());
    let stale = f.structure("earlier", &scope, &bad, false).unwrap();
    assert!(f.evidence("next", stale, body()).is_err());
    let mut other = f.clone();
    other.id = "different".into();
    assert!(
        other
            .evidence(
                "next",
                f.structure("next", &scope, &bad, false).unwrap(),
                body()
            )
            .is_err()
    );
    let partial = measure("x + x # x * 2", false).unwrap();
    let grade = f.grade(&partial, "next", false, None).unwrap();
    assert_eq!(grade.passed, 1);
    assert_eq!(grade.failures, ["old expression"]);
    assert_eq!(grade.not_run.len(), 2);
}

#[test]
fn explicit_null_and_structured_answers_keep_their_types_outside_the_guest() {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("examples.json");
    let files = files("x + x");
    let raw = json!({"kind":"function", "entry":"cost.py", "function":"double", "cases":[
        {"name":"missing lookup","args":[1],"before":1},
        {"name":"preserve","args":[2],"before":4,"after":4}
    ]})
    .to_string();
    std::fs::write(&path, &raw).unwrap();
    let hash = digest("bolt.contract-file/1", &[raw.as_bytes()]);
    let mut ids = BTreeSet::new();
    assert!(Frozen::load(&path, &files, None).is_err());
    for expected in [json!(null), json!("null"), json!({"key":[false, 2,"="]})] {
        let choice = format!("{hash}={expected}");
        let mut frozen = Frozen::load(&path, &files, Some(&choice)).unwrap();
        let Contract::Function { cases, .. } = &frozen.plan else {
            panic!()
        };
        assert_eq!(cases[0].after, expected);
        assert_eq!(frozen.answered, Some(1));
        assert!(ids.insert(frozen.id.clone()));
        frozen.current(&files).unwrap();
        let guest = serde_json::to_value(frozen.plan.request(0).unwrap()).unwrap();
        assert_eq!(guest["inputs"], json!([[1], [2]]));
        assert!(guest.get("after").is_none());
        for stale in [None, Some(0), Some(2), Some(usize::MAX)] {
            frozen.answered = stale;
            assert!(frozen.current(&files).is_err());
        }
    }
}

#[test]
fn even_the_current_file_id_cannot_authorize_replacing_an_existing_expectation() {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("examples.json");
    let files = files("x + x");
    let raw = sample().to_string();
    std::fs::write(&path, &raw).unwrap();
    Frozen::load(&path, &files, None)
        .unwrap()
        .current(&files)
        .unwrap();
    let hash = digest("bolt.contract-file/1", &[raw.as_bytes()]);
    assert!(Frozen::load(&path, &files, Some(&format!("{hash}=7"))).is_err());
    assert!(witness::answer(r#"{"a":1,"\u0061":2}"#).is_err());
    assert!(witness::answer(&"0".repeat(2049)).is_err());
}

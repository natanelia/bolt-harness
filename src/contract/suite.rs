//! Explicitly selected read-only test files, each in a fresh guest. Observe a single
//! assertion failure and at least one adjacent pass, then require the exact
//! same inventory to pass. This is weaker than an external output oracle.
use super::*;
pub const PY: &str = include_str!("../../guest/suite.py");
pub const JS: &str = include_str!("../../guest/suite.mjs");

pub fn adapter(entry: &str) -> (&'static str, &'static str) {
    if entry.ends_with(".py") {
        ("_nymcode_frozen_suite.py", PY)
    } else {
        ("_nymcode_frozen_suite.mjs", JS)
    }
}
impl Frozen {
    pub fn suite(entry: &str, regressions: &[String], files: &Files) -> Result<Self> {
        let plan = Contract::Suite {
            entry: entry.to_string(),
            regressions: regressions.to_vec(),
        };
        plan.validate(files)?;
        let mut parts = vec![entry.as_bytes(), files[entry].as_bytes()];
        for path in regressions {
            parts.extend([path.as_bytes(), files[path].as_bytes()]);
        }
        let identity = digest("bolt.test-file/1", &parts);
        let id = hash_json("bolt.contract/1", &(&identity, checker_id(), &plan));
        Ok(Self {
            path: None,
            answered: None,
            identity,
            id,
            plan,
        })
    }
}
pub(crate) fn test_name(entry: &str) -> Result<()> {
    if !matches!(
        entry.rsplit_once('.').map(|pair| pair.1),
        Some("py" | "mjs" | "cjs" | "js" | "ts" | "mts" | "cts")
    ) {
        return Err(Problem::blocked(
            "Choose a Python unittest or Node test file.",
        ));
    }
    Ok(())
}
pub fn validate(entry: &str, files: &Files) -> Result<()> {
    test_name(entry)?;
    if !files.contains_key(entry) {
        return Err(Problem::blocked(
            "--test requires an existing Python unittest or Node test file.",
        ));
    }
    let (reserved, _) = adapter(entry);
    if files.keys().any(|path| path.eq_ignore_ascii_case(reserved)) {
        return Err(Problem::blocked(
            "A source path conflicts with the frozen test adapter.",
        ));
    }
    Ok(())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Test {
    #[serde(skip)]
    member: usize,
    name: String,
    state: String,
    line: Option<u32>,
    detail: Option<String>,
}

fn incomplete() -> Problem {
    Problem::partial(
        "Test file did not yield 2–64 distinct complete tests. Skips, subtests, setup failures and unexpected errors are unsupported.",
    )
}
fn read_row(row: &Row, entry: &str) -> Result<Vec<Test>> {
    if row.id != 0 || row.kind != "return" || row.after != [json!(entry)] {
        return Err(incomplete());
    }
    let rows: Vec<Test> = serde_json::from_value(row.value.clone()).map_err(|_| incomplete())?;
    if !(1..=64).contains(&rows.len()) {
        return Err(incomplete());
    }
    let mut seen = BTreeSet::new();
    for test in &rows {
        if test.name.trim().is_empty()
            || test.name.len() > 160
            || test.name.chars().any(char::is_control)
            || !seen.insert(&test.name)
        {
            return Err(incomplete());
        }
        source::safe_text(&test.name)?;
        match test.state.as_str() {
            "pass" if test.line.is_none() && test.detail.is_none() => (),
            "assertion"
                if test.line.is_some_and(|v| v > 0)
                    && test.detail.as_ref().is_some_and(|d| d.len() <= 1024) =>
            {
                source::safe_text(test.detail.as_ref().unwrap())?;
            }
            _ => return Err(incomplete()),
        }
    }
    Ok(rows)
}

/// A task may move one prior failing regression to the front. Every
/// remaining file keeps its relative order. Numbers on the wire start at 1.
pub(crate) fn test_order(count: usize, first: Option<u8>) -> Option<Vec<usize>> {
    if count > 4 {
        return None;
    }
    let mut order: Vec<_> = (0..count).collect();
    if let Some(test) = first.map(usize::from) {
        if !(2..=count).contains(&test) {
            return None;
        }
        order[..test].rotate_right(1);
    }
    Some(order)
}

fn read(
    body: &ResponseBody,
    entry: &str,
    regressions: &[String],
    order: &[usize],
) -> Result<Vec<Test>> {
    let members = order.len();
    if body.error.is_some()
        || body.line.is_some()
        || body.rows.len() != members
        || !(1..=regressions.len() + 1).contains(&members)
    {
        return Err(incomplete());
    }
    let mut inventory = vec![];
    for (&i, row) in order.iter().zip(&body.rows) {
        let path = if i == 0 { entry } else { &regressions[i - 1] };
        for mut test in read_row(row, path)? {
            test.member = i;
            if !regressions.is_empty() {
                test.name = format!("[{}] {}", i + 1, test.name);
            }
            inventory.push(test);
        }
    }
    // A single completed test can disprove a candidate, never establish
    // the reproducer and independent preservation case by itself.
    let minimum = if members == regressions.len() + 1 {
        2
    } else {
        1
    };
    if !(minimum..=64).contains(&inventory.len()) {
        return Err(incomplete());
    }
    Ok(inventory)
}

#[cfg(test)]
fn grade(
    entry: &str,
    ev: &Evidence,
    baseline: bool,
    previous: Option<&Evidence>,
    label: &str,
) -> Result<Grade> {
    group_grade(entry, &[], ev, baseline, previous, label)
}

pub fn group_grade(
    entry: &str,
    regressions: &[String],
    ev: &Evidence,
    baseline: bool,
    previous: Option<&Evidence>,
    label: &str,
) -> Result<Grade> {
    let original = if baseline {
        ev
    } else {
        previous
            .filter(|e| e.contract == ev.contract && e.revision != ev.revision)
            .ok_or_else(incomplete)?
    };
    let full = regressions.len() + 1;
    if original.host_rejection
        || original.stopped_after.is_some()
        || original.tested_first.is_some()
        || ev.host_rejection
        || ev.tested_first.is_some() && ev.stopped_after.is_none()
    {
        return Err(incomplete());
    }
    let members = match ev.stopped_after.map(usize::from) {
        None => full,
        Some(n) if !baseline && (1..full).contains(&n) => n,
        _ => return Err(incomplete()),
    };
    let canonical = test_order(full, None).ok_or_else(incomplete)?;
    let order = test_order(full, ev.tested_first).ok_or_else(incomplete)?;
    let attempted = &order[..members];
    let before = read(&original.observed, entry, regressions, &canonical)?;
    let rows = read(&ev.observed, entry, regressions, attempted)?;
    let names: Vec<&str> = before.iter().map(|t| t.name.as_str()).collect();
    let expected: Vec<_> = attempted
        .iter()
        .flat_map(|member| before.iter().filter(move |t| t.member == *member))
        .collect();
    if !rows
        .iter()
        .map(|t| t.name.as_str())
        .eq(expected.iter().map(|t| t.name.as_str()))
    {
        return Err(Problem::partial(
            "Test inventory or order changed between the base and candidate. No success claim.",
        ));
    }
    if members != full
        && rows
            .iter()
            .find(|t| t.state == "assertion")
            .map(|t| t.member)
            != attempted.last().copied()
    {
        // Only the first complete failing member can authorize a stop.
        return Err(incomplete());
    }
    let witnesses = before
        .iter()
        .enumerate()
        .filter(|(_, t)| t.state == "assertion")
        .map(|(i, _)| i)
        .collect::<Vec<_>>();
    let [witness] = witnesses.as_slice() else {
        return Err(Problem::partial(
            "Expected exactly one reproducible assertion and at least one adjacent passing test. No change was attempted.",
        ));
    };
    if before[*witness].member != 0 {
        return Err(Problem::partial(
            "A regression file failed on the base. The agreed assertion must be in the primary --test file.",
        ));
    }
    let mut example = *witness;
    let mut failures = vec![];
    if !baseline {
        for (i, t) in rows.iter().enumerate() {
            if t.state != "pass" {
                if failures.is_empty() {
                    example = i;
                }
                failures.push(t.name.clone());
            }
        }
    }
    let test = &rows[example];
    let prior = expected[example];
    let path = if test.member == 0 {
        entry
    } else {
        &regressions[test.member - 1]
    };
    Ok(Grade {
        revision: ev.revision.clone(),
        contract: ev.contract.clone(),
        check: label.into(),
        baseline,
        observed_digest: hash_json("bolt.observations/1", &ev.observed),
        total: before.len(),
        passed: rows.len() - failures.len(),
        failures,
        not_run: before
            .iter()
            .filter(|test| !attempted.contains(&test.member))
            .map(|test| test.name.clone())
            .collect(),
        skips: 0,
        example: json!({"name":test.name,"path":path,"line":test.line.or(prior.line),"before":prior.state,"expected":"pass",
            "actual":test.state,"diagnostic":test.detail,"inventory":hash_json("bolt.tests/1",&names)}),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn row(id: &str, passes: bool) -> Value {
        if passes {
            json!({"name":id,"state":"pass"})
        } else {
            json!({"name":id,"state":"assertion","line":3,"detail":"42 != 12"})
        }
    }
    fn body(tests: Vec<Value>) -> ResponseBody {
        ResponseBody {
            error: None,
            line: None,
            rows: vec![Row {
                id: 0,
                kind: "return".into(),
                value: json!(tests),
                after: vec![json!("tests/test_app.py")],
            }],
        }
    }
    fn ev(tests: Vec<Value>, rev: &str) -> Evidence {
        Evidence {
            revision: rev.to_owned(),
            contract: "frozen".into(),
            observed: body(tests),
            host_rejection: false,
            stopped_after: None,
            tested_first: None,
        }
    }
    fn original() -> Evidence {
        ev(vec![row("fix", false), row("keep", true)], "base")
    }
    fn grade_after(rows: Vec<Value>) -> Result<Grade> {
        grade(
            "tests/test_app.py",
            &ev(rows, "child"),
            false,
            Some(&original()),
            "unit",
        )
    }
    #[test]
    fn only_the_same_full_inventory_may_succeed() {
        assert_eq!(
            grade_after(vec![row("fix", true), row("keep", true)])
                .unwrap()
                .passed,
            2
        );
        let bad = grade_after(vec![row("fix", true), row("keep", false)]).unwrap();
        assert_eq!(bad.failures, vec!["keep"]);
        for rows in [
            vec![row("fix", true)],
            vec![row("fix", true), row("new", true)],
            vec![row("keep", true), row("fix", true)],
            vec![row("fix", true), row("fix", true)],
            vec![row("fix", true), json!({"name":"keep","state":"skip"})],
            vec![
                row("fix", true),
                json!({"name":"keep","state":"pass","ignored":true}),
            ],
            vec![row("fix", true), json!({"name":"keep","state":"error"})],
        ] {
            assert!(grade_after(rows).is_err());
        }
    }
    #[test]
    fn groups_bind_members_and_require_a_clean_regression_baseline() {
        fn grouped(first: bool, second: bool, rev: &str) -> Evidence {
            let mut ev = ev(vec![row("primary", first)], rev);
            let mut extra = body(vec![row("protected", second)]).rows.remove(0);
            extra.after = vec![json!("tests/guard.test.mjs")];
            ev.observed.rows.push(extra);
            ev
        }
        let base = grouped(false, true, "base");
        let protected = vec!["tests/guard.test.mjs".to_owned()];
        let grade = |ev: &Evidence, baseline: bool| {
            group_grade(
                "tests/test_app.py",
                &protected,
                ev,
                baseline,
                Some(&base),
                "unit",
            )
        };
        assert_eq!(grade(&base, true).unwrap().passed, 2);
        assert!(grade(&grouped(true, false, "base"), true).is_err());
        let after = grouped(true, true, "child");
        assert_eq!(grade(&after, false).unwrap().passed, 2);
        let failure = grade(&grouped(true, false, "child"), false).unwrap();
        assert_eq!(failure.example["path"], "tests/guard.test.mjs");
        assert_eq!(failure.failures, vec!["[2] protected"]);
        for mode in 0..5 {
            let mut invalid = after.clone();
            let rows = &mut invalid.observed.rows;
            match mode {
                0 => {
                    rows.pop();
                }
                1 => rows.swap(0, 1),
                2 => rows[1].value[0]["name"] = json!("renamed"),
                3 => rows[0].value[0]["state"] = json!("skip"),
                _ => rows[1].id = 1,
            }
            assert!(grade(&invalid, false).is_err());
        }
    }

    #[test]
    fn stopped_groups_need_complete_observed_members_and_a_real_failure() {
        let protected = vec!["guard.py".to_owned(), "second.py".to_owned()];
        let mut base = ev(vec![row("stale", false)], "base");
        for (i, path) in protected.iter().enumerate() {
            let mut extra = body(vec![row("preserve", true), row(&format!("edge{i}"), true)])
                .rows
                .remove(0);
            extra.after = vec![json!(path)];
            base.observed.rows.push(extra);
        }
        let grade = |e: &Evidence| {
            group_grade(
                "tests/test_app.py",
                &protected,
                e,
                false,
                Some(&base),
                "unit",
            )
        };
        let mut first = base.clone();
        first.revision = "child".to_owned();
        first.observed.rows.truncate(1);
        assert!(grade(&first).is_err());
        first.stopped_after = Some(1);
        let early = grade(&first).unwrap();
        assert_eq!((early.passed, early.total, early.skips), (0, 5, 0));
        assert_eq!(early.failures, ["[1] stale"]);
        assert_eq!(
            early.not_run,
            ["[2] preserve", "[2] edge0", "[3] preserve", "[3] edge1"]
        );
        assert!(group_grade("tests/test_app.py", &protected, &first, true, None, "unit").is_err());

        let mut second = base.clone();
        second.revision = "child".to_owned();
        second.observed.rows.truncate(2);
        second.stopped_after = Some(2);
        second.observed.rows[0].value = json!([row("stale", true)]);
        second.observed.rows[1].value[1] = row("edge0", false);
        let late = grade(&second).unwrap();
        assert_eq!((late.passed, late.total), (2, 5));
        assert_eq!(late.failures, ["[2] edge0"]);
        assert_eq!(late.not_run, ["[3] preserve", "[3] edge1"]);
        assert_eq!(late.example["path"], "guard.py");
        assert_eq!(late.example["inventory"], early.example["inventory"]);
        for mode in 0..15 {
            let mut wrong = second.clone();
            let rows = &mut wrong.observed.rows;
            match mode {
                0 => wrong.stopped_after = None,
                1 => wrong.stopped_after = Some(0),
                2 => wrong.stopped_after = Some(1),
                3 => wrong.stopped_after = Some(3),
                4 => wrong.stopped_after = Some(255),
                5 => rows[1].value[1] = row("edge0", true),
                6 => rows[1].value[1] = row("renamed", false),
                7 => rows[1].value = json!([row("preserve", false)]),
                8 => rows[0].value[0] = row("stale", false),
                9 => rows[1].after = vec![json!("second.py")],
                10 => rows[1].value[1]["state"] = json!("skip"),
                11 => rows[1].value[1]["line"] = json!(null),
                12 => wrong.host_rejection = true,
                13 => wrong.observed.error = Some("ignored".into()),
                _ => rows[1].value.as_array_mut().unwrap().reverse(),
            }
            assert!(grade(&wrong).is_err(), "mode {mode}");
        }
    }

    #[test]
    fn every_retry_order_preserves_the_frozen_inventory_and_can_only_shorten_failures() {
        for count in 2..=4 {
            let extra: Vec<_> = (1..count).map(|i| format!("case{i}.py")).collect();
            let mut base = ev(vec![row("check", false)], "base");
            for path in &extra {
                let mut item = body(vec![row("check", true)]).rows.remove(0);
                item.after = vec![json!(path)];
                base.observed.rows.push(item);
            }
            let grade = |e: &Evidence| {
                group_grade("tests/test_app.py", &extra, e, false, Some(&base), "unit")
            };
            let mut all = base.clone();
            all.revision = "next".into();
            all.observed.rows[0].value[0] = row("check", true);
            let complete = grade(&all).unwrap();
            assert!(complete.complete_pass());
            for priority in 1..=count {
                let first = (priority > 1).then_some(priority as u8);
                let order = test_order(count, first).unwrap();
                assert_eq!(order[0], priority - 1);
                assert!(order[1..].windows(2).all(|w| w[0] < w[1]));
                let mut held = all.clone();
                held.tested_first = first;
                if first.is_some() {
                    assert!(grade(&held).is_err());
                }
                for n in 1..count {
                    let mut attempt = held.clone();
                    attempt.stopped_after = Some(n as u8);
                    attempt.observed.rows = order[..n]
                        .iter()
                        .map(|i| all.observed.rows[*i].clone())
                        .collect();
                    assert!(grade(&attempt).is_err(), "passing prefix");
                    attempt.observed.rows[n - 1].value[0] = row("check", false);
                    let failure = grade(&attempt).unwrap();
                    assert!(!failure.complete_pass());
                    assert_eq!(failure.failures, [format!("[{}] check", order[n - 1] + 1)]);
                    assert_eq!(
                        failure.not_run,
                        order[n..]
                            .iter()
                            .map(|i| format!("[{}] check", i + 1))
                            .collect::<Vec<_>>()
                    );
                    assert_eq!((failure.passed, failure.total), (n - 1, count));
                    assert_eq!(failure.example["inventory"], complete.example["inventory"]);
                    assert!(
                        group_grade("tests/test_app.py", &extra, &attempt, true, None, "unit")
                            .is_err()
                    );
                    for other in [None, Some(0), Some(1), Some(2), Some(3), Some(4), Some(255)] {
                        if other != first {
                            let mut bad = attempt.clone();
                            bad.tested_first = other;
                            assert!(grade(&bad).is_err(), "substituted test order");
                        }
                    }
                    if n > 1 {
                        attempt.observed.rows[0].value[0] = row("check", false);
                        assert!(
                            grade(&attempt).is_err(),
                            "stop occurred after a known contradiction"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn passing_or_ambiguous_baselines_require_operator_input() {
        for rows in [
            vec![row("fix", true), row("keep", true)],
            vec![row("fix", false), row("keep", false)],
            vec![
                row("fix", true),
                json!({"name":"keep","state":"assertion","detail":"no source line"}),
            ],
        ] {
            assert!(grade("tests/test_app.py", &ev(rows, "base"), true, None, "unit").is_err());
        }
    }
    #[test]
    fn bad_setup_and_missing_observations_are_incomplete() {
        let entries = vec![row("fix", true), row("keep", true)];
        for i in 0..6 {
            let mut e = ev(entries.clone(), "child");
            match i {
                0 => e.observed.rows.clear(),
                1 => e.observed.error = Some("ImportError".into()),
                2 => e.observed.rows[0].after.clear(),
                3 => e.observed.rows[0].kind = "throw".into(),
                4 => e.contract = "new".into(),
                _ => e.revision = "base".into(),
            }
            assert!(grade("tests/test_app.py", &e, false, Some(&original()), "unit").is_err());
        }
    }
}

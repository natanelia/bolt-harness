//! Independent checks on a completed private revision. The old task is
//! evidence about the prior run. Its grants and verdict never transfer.
use super::*;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Regrade {
    pub original: Option<Prefix>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Prefix {
    contract: String,
    plan: String,
    // Calls and structural counts are distinct ordered lists. Additional
    // calls shift the row numbers of the counts, never the original calls.
    primary: usize,
    counts: usize,
    baseline: Option<String>,
}

fn inventory(plan: &Contract) -> (usize, usize) {
    match plan {
        Contract::Text { cases } => (0, cases.len()),
        Contract::Suite { regressions, .. } => (1 + regressions.len(), 0),
        Contract::Function {
            cases, structure, ..
        } => (cases.len(), structure.len()),
    }
}

impl Contract {
    /// A retained digest commits to all observations and to the controller's
    /// disposition. A fresh full run may supply more rows after exactly the
    /// same failure. Never project a short run onto an earlier full digest.
    pub(crate) fn matches_prior(&self, evidence: &Evidence, prior: &str) -> bool {
        if hash_json("bolt.evidence/1", evidence) == prior {
            return true;
        }
        if !matches!(self, Contract::Suite { .. }) || evidence.stopped_after.is_some() {
            return false;
        }
        // At most four orders and three stopping points. Only the digest
        // of a previously validated stop can authorize a shorter comparison.
        // A full repeated check still commits to every formerly observed row.
        let count = evidence.observed.rows.len();
        if evidence.tested_first.is_some() || !(2..=4).contains(&count) {
            return false;
        }
        for first in 1..=count {
            let mut prefix = evidence.clone();
            if first > 1 {
                prefix.observed.rows[..first].rotate_right(1);
                prefix.tested_first = Some(first as u8);
            }
            for n in (1..count).rev() {
                prefix.observed.rows.truncate(n);
                prefix.stopped_after = Some(n as u8);
                if hash_json("bolt.evidence/1", &prefix) == prior {
                    return true;
                }
            }
        }
        false
    }
}

impl Prefix {
    fn from(frozen: &Frozen, baseline: Option<&Evidence>) -> Self {
        let (primary, counts) = inventory(&frozen.plan);
        Self {
            contract: frozen.id.clone(),
            plan: hash_json("bolt.original-plan/1", &frozen.plan),
            primary,
            counts,
            baseline: baseline.map(|e| hash_json("bolt.evidence/1", e)),
        }
    }

    fn kept(&self, plan: &Contract) -> bool {
        let (primary, counts) = inventory(plan);
        if !valid_hex(&self.contract, 64)
            || self
                .baseline
                .as_deref()
                .is_some_and(|id| !valid_hex(id, 64))
            || self.primary > primary
            || self.counts > counts
        {
            return false;
        }
        let mut retained = plan.clone();
        match &mut retained {
            Contract::Text { cases } if self.counts >= 2 => cases.truncate(self.counts),
            Contract::Function {
                cases, structure, ..
            } if self.primary >= 2 => {
                cases.truncate(self.primary);
                structure.truncate(self.counts);
            }
            Contract::Suite { regressions, .. } if self.primary > 0 => {
                regressions.truncate(self.primary - 1)
            }
            _ => return false,
        }
        self.plan == hash_json("bolt.original-plan/1", &retained)
    }

    fn extended(&self, plan: &Contract) -> bool {
        self.baseline.is_some() && self.kept(plan) && inventory(plan) != (self.primary, self.counts)
    }

    pub(super) fn for_fork(
        source: &Receipt,
        child: &Receipt,
        row: &history::Revision,
    ) -> Result<Self> {
        if let (Some(earlier), Some(new)) = (&source.frozen, &child.frozen) {
            let prefix = Self::from(earlier, source.before.as_ref());
            if row.check_digest.is_some() && prefix.extended(&new.plan) {
                return Ok(prefix);
            }
        }
        Err(Problem::blocked(
            "A fork requires the original checks or an appended set of cases on a previously checked revision. Keep the original inputs, selectors, order and expectations.",
        ))
    }

    fn compare(&self, plan: &Contract, evidence: &Evidence, prior: &str) -> Result<()> {
        let (primary, counts) = inventory(plan);
        let (provided, retained) = if evidence.host_rejection {
            if self.counts == 0 || !plan.has_structure() {
                return Err(damaged());
            }
            (0, 0)
        } else if let Some(n) = evidence.stopped_after.map(usize::from) {
            if !matches!(plan, Contract::Suite { .. })
                || !(1..self.primary).contains(&n)
                || contract::test_order(self.primary, evidence.tested_first).is_none()
            {
                return Err(damaged());
            }
            (n, n)
        } else {
            (primary, self.primary)
        };
        if primary < self.primary
            || counts < self.counts
            || evidence.observed.rows.len() != provided + counts
        {
            return Err(damaged());
        }
        let mut sample = evidence.clone();
        sample.contract.clone_from(&self.contract);
        let rows = &mut sample.observed.rows;
        rows.truncate(provided + self.counts);
        rows.drain(retained..provided);
        // Guest suite members each return a single row with id 0. Only
        // host-computed count rows use the offset after the VM call list.
        for (index, row) in rows.iter_mut().skip(retained).enumerate() {
            row.id = self.primary + index;
        }
        if !plan.matches_prior(&sample, prior) {
            return Err(Problem::blocked(
                "The repeated observations disagree with the earlier check. Investigate before relying on this result.",
            ));
        }
        Ok(())
    }
}

impl Receipt {
    /// An old full result commits to its original calls. Only repeat a
    /// shortened check when the parent recorded the same rejection.
    pub fn can_reject_early(&self, evidence: &Evidence, base: bool) -> bool {
        let Some(parent) = self.parent.as_ref() else {
            return true;
        };
        if base {
            return false;
        }
        if parent.revision != evidence.revision {
            return true;
        }
        let Some(prior) = &parent.prior_check else {
            return true;
        };
        let prefix = parent
            .extension
            .as_ref()
            .or_else(|| parent.regrade.as_ref().and_then(|r| r.original.as_ref()));
        if let Some(prefix) = prefix {
            self.frozen
                .as_ref()
                .is_some_and(|f| prefix.compare(&f.plan, evidence, prior).is_ok())
        } else {
            hash_json("bolt.evidence/1", evidence) == *prior
        }
    }

    fn validate_extension(&self, parent: &Parent, prefix: &Prefix) -> Result<()> {
        let frozen = self.frozen.as_ref().ok_or_else(damaged)?;
        let prior = parent.prior_check.as_ref().ok_or_else(damaged)?;
        if !matches!(self.intent.as_str(), "fix" | "run" | "chat")
            || self.provider == "none"
            || parent.branch.is_none()
            || parent.regrade.is_some()
            || !prefix.extended(&frozen.plan)
            || self.restored.is_some() != (self.usage.edits > 1)
            || (self.usage.edits == 1 && self.revision != parent.revision)
        {
            return Err(damaged());
        }
        if let Some(base) = &self.before {
            prefix.compare(
                &frozen.plan,
                base,
                prefix.baseline.as_ref().ok_or_else(damaged)?,
            )?;
        }
        // Compare the selected attempt, never a different revision that
        // happens to be the last patch in either receipt.
        let held = self.restored.as_deref().or(self.after.as_ref());
        if let Some(evidence) = held {
            frozen.grade(evidence, &parent.revision, false, self.before.as_ref())?;
            prefix.compare(&frozen.plan, evidence, prior)?;
        } else if self.usage.edits > 1 || self.status == Status::Verified {
            return Err(damaged());
        }
        Ok(())
    }

    pub(crate) fn validate_regrade(&self) -> Result<()> {
        if let Some(parent) = self.parent.as_ref()
            && let Some(prefix) = &parent.extension
        {
            return self.validate_extension(parent, prefix);
        }
        if self.restored.is_some() {
            return Err(damaged());
        }
        let Some(parent) = self.parent.as_ref() else {
            return Ok(());
        };
        let Some(regrade) = &parent.regrade else {
            return if self.intent == "check" {
                Err(damaged())
            } else {
                Ok(())
            };
        };
        if self.intent != "check"
            || self.provider != "none"
            || self.usage.decisions != 0
            || self.usage.edits > 1
            || self.usage.checks > 2
            || parent.branch.is_none()
            || (!self.patch.is_empty() && self.revision != parent.revision)
        {
            return Err(damaged());
        }
        let frozen = self.frozen.as_ref().ok_or_else(damaged)?;
        match &regrade.original {
            Some(prefix) if prefix.kept(&frozen.plan) => {
                for (sample, expected) in [
                    (&self.before, &prefix.baseline),
                    (&self.after, &parent.prior_check),
                ] {
                    if let (Some(evidence), Some(id)) = (sample, expected) {
                        prefix.compare(&frozen.plan, evidence, id)?;
                    }
                }
            }
            None if parent.prior_check.is_none() => (),
            _ => return Err(damaged()),
        }
        Ok(())
    }
}

impl Store {
    pub fn reassess(
        &self,
        task: &str,
        expected: Option<&str>,
        child: &Receipt,
        original: &Original,
    ) -> Result<(Parent, String)> {
        if expected.is_some_and(|id| !valid_hex(id, 64)) {
            return Err(Problem::blocked(
                "Supply the full candidate ID shown by nymcode revisions.",
            ));
        }
        let frozen = child.frozen.as_ref().ok_or_else(|| {
            Problem::blocked("A private candidate needs a fresh --contract or --test.")
        })?;
        let history = self.history(task, expected)?;
        let source = &history.receipt;
        if source.outstanding() || source.status == Status::Unresolved {
            return Err(Problem::recovery(
                "Reconcile the source task before checking its candidates.",
            ));
        }
        if !matches!(
            source.intent.as_str(),
            "fix" | "run" | "chat" | "check" | "recipe"
        ) || source.problems.iter().any(|p| {
            matches!(
                p.status,
                Status::Unresolved | Status::Blocked | Status::Stale
            )
        }) {
            return Err(Problem::blocked(
                "This task cannot supply a retained candidate.",
            ));
        }
        source.current()?;
        if source.scope != child.scope {
            return Err(Problem::stale(
                "Confirm the same project, file identities, bytes and exact selection for an independent check.",
            ));
        }
        let row = history.chosen()?;
        let prior = source
            .frozen
            .as_ref()
            .map(|f| Prefix::from(f, source.before.as_ref()));
        if prior
            .as_ref()
            .is_some_and(|prefix| !prefix.kept(&frozen.plan))
        {
            return Err(Problem::blocked(
                "Keep the original checks, order, selectors and expectations. Append additional cases to the same contract.",
            ));
        }
        let origin = Parent {
            task: source.task.clone(),
            revision: row.revision.clone(),
            status: source.status,
            elapsed_us: source.elapsed_us,
            decisions: source.usage.decisions,
            branch: Some(row.index),
            prior_check: row.check_digest.clone(),
            regrade: Some(Regrade { original: prior }),
            extension: None,
        };
        let patch = history.patch.unwrap_or(history.receipt.patch);
        let files = edit::apply(&child.scope, original, &patch)?;
        if child.scope.private_id(&files, original)? != origin.revision {
            return Err(Problem::recovery(
                "The saved patch does not reproduce the selected private revision.",
            ));
        }
        Ok((origin, patch))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::guest::{ResponseBody, Row};

    fn plan() -> Contract {
        serde_json::from_value(json!({
            "kind":"function","entry":"demo.js","function":"sum",
            "cases":[
                {"name":"first","args":[1],"before":2,"after":3},
                {"name":"second","args":[2],"before":4,"after":4}
            ],
            "structure":[
                {"name":"constant","path":"demo.js","literal":"const","before":1,"after":1}
            ]
        }))
        .unwrap()
    }

    fn prefix(plan: &Contract) -> Prefix {
        Prefix::from(
            &Frozen {
                id: "d".repeat(64),
                identity: "a".repeat(64),
                path: None,
                answered: None,
                plan: plan.clone(),
            },
            None,
        )
    }
    fn evidence(id: &str, values: &[u32]) -> Evidence {
        Evidence {
            contract: id.repeat(64),
            revision: "b".repeat(64),
            host_rejection: false,
            stopped_after: None,
            tested_first: None,
            observed: ResponseBody {
                error: None,
                line: None,
                rows: values
                    .iter()
                    .enumerate()
                    .map(|(id, v)| Row {
                        id,
                        kind: "return".into(),
                        value: json!(v),
                        after: vec![],
                    })
                    .collect(),
            },
        }
    }

    #[test]
    fn adding_calls_cannot_hide_a_changed_count_or_observation() {
        let mut plan = plan();
        let prior = prefix(&plan);
        let expected = hash_json("bolt.evidence/1", &evidence("d", &[3, 4, 1]));
        let Contract::Function {
            cases, structure, ..
        } = &mut plan
        else {
            unreachable!()
        };
        let mut next = cases[0].clone();
        next.name = "third".into();
        next.args = vec![json!(7)];
        cases.push(next);
        let mut added = structure[0].clone();
        added.name = "other".into();
        added.literal = Some("new".into());
        structure.push(added);
        assert!(prior.kept(&plan));
        let input = evidence("e", &[3, 4, 7, 1, 6]);
        prior.compare(&plan, &input, &expected).unwrap();
        // The prior digest determines which calls have to be repeated.
        // Only host rows carry shifted IDs on a source-only rejection.
        let mut rejected = evidence("d", &[3, 4, 0]);
        rejected.host_rejection = true;
        rejected.observed.rows.drain(..2);
        let proof = hash_json("bolt.evidence/1", &rejected);
        let mut retry = evidence("e", &[3, 4, 7, 0, 6]);
        retry.host_rejection = true;
        retry.observed.rows.drain(..3);
        prior.compare(&plan, &retry, &proof).unwrap();
        assert!(prior.compare(&plan, &input, &proof).is_err());
        assert!(prior.compare(&plan, &retry, &expected).is_err());
        retry.observed.rows[0].value = json!(1);
        assert!(prior.compare(&plan, &retry, &proof).is_err());
        // Even identical count values cannot substitute for prior calls.
        assert!(prior.compare(&plan, &retry, &expected).is_err());
        for values in [vec![2, 4, 7, 1, 6], vec![3, 4, 1, 0, 6], vec![3, 4, 7, 1]] {
            assert!(
                prior
                    .compare(&plan, &evidence("e", &values), &expected)
                    .is_err()
            );
        }
        let mut late = input.clone();
        late.revision = "a".repeat(64);
        assert!(prior.compare(&plan, &late, &expected).is_err());
        let mut alias = input;
        alias.observed.rows[0].after.push(json!(true));
        assert!(prior.compare(&plan, &alias, &expected).is_err());
        for field in ["purpose", "function", "entry", "args", "after", "literal"] {
            let mut changed = serde_json::to_value(&plan).unwrap();
            match field {
                "purpose" => changed[field] = json!("feature"),
                "args" => changed["cases"][0][field] = json!([2]),
                "after" => changed["cases"][0][field] = json!(1),
                "literal" => changed["structure"][0][field] = json!("var"),
                _ => changed[field] = json!("other"),
            }
            assert!(!prior.kept(&serde_json::from_value(changed).unwrap()));
        }
    }

    #[test]
    fn replaying_a_full_suite_preserves_every_previously_tested_regression() {
        let suite = |count: usize| Contract::Suite {
            entry: "primary.py".into(),
            regressions: (1..count).map(|i| format!("r{i}.py")).collect(),
        };
        let original = suite(3);
        let prior = prefix(&original);
        let larger = suite(4);
        let mut full = evidence("e", &[1, 2, 3, 4]);
        let mut old = evidence("d", &[3, 1]);
        for sample in [&mut full, &mut old] {
            for row in &mut sample.observed.rows {
                row.id = 0;
            }
        }
        old.stopped_after = Some(2);
        old.tested_first = Some(3);
        let digest = hash_json("bolt.evidence/1", &old);
        prior.compare(&larger, &full, &digest).unwrap();
        for i in 0..4 {
            let mut changed = full.clone();
            changed.observed.rows[i].value = json!(123);
            assert_eq!(
                prior.compare(&larger, &changed, &digest).is_ok(),
                i == 1 || i == 3
            );
        }
        let mut repeated = old.clone();
        repeated.contract = full.contract.clone();
        prior.compare(&larger, &repeated, &digest).unwrap();
        repeated.tested_first = Some(4);
        assert!(prior.compare(&larger, &repeated, &digest).is_err());
        let mut shorter = old.clone();
        shorter.observed.rows.truncate(1);
        shorter.stopped_after = Some(1);
        assert!(!original.matches_prior(&shorter, &digest));
    }

    #[test]
    fn extending_a_suite_keeps_focused_test_and_ordered_regressions() {
        let suite = |entry: &str, names: &[&str]| Contract::Suite {
            entry: entry.into(),
            regressions: names.iter().map(|s| s.to_string()).collect(),
        };
        let original = suite("test.py", &["a.py", "b.py"]);
        let prior = prefix(&original);
        let larger = suite("test.py", &["a.py", "b.py", "c.py"]);
        assert!(prior.kept(&larger));
        assert!(!prior.kept(&suite("alt.py", &["a.py", "b.py"])));
        assert!(!prior.kept(&suite("test.py", &["b.py", "a.py"])));
        assert!(!prior.kept(&suite("test.py", &["a.py"])));
        let mut first = evidence("d", &[1, 2, 3]);
        let mut next = evidence("e", &[1, 2, 3, 4]);
        for sample in [&mut first, &mut next] {
            for row in &mut sample.observed.rows {
                row.id = 0;
            }
        }
        prior
            .compare(&larger, &next, &hash_json("bolt.evidence/1", &first))
            .unwrap();
        let full = hash_json("bolt.evidence/1", &first);
        first.observed.rows.truncate(2);
        first.stopped_after = Some(2);
        let stopped = hash_json("bolt.evidence/1", &first);
        prior.compare(&larger, &next, &stopped).unwrap();
        next.observed.rows.truncate(2);
        next.stopped_after = Some(2);
        prior.compare(&larger, &next, &stopped).unwrap();
        assert!(prior.compare(&larger, &next, &full).is_err());
        next.observed.rows[1].value = json!(99);
        assert!(prior.compare(&larger, &next, &stopped).is_err());
        next.observed.rows.truncate(1);
        next.stopped_after = Some(1);
        assert!(prior.compare(&larger, &next, &stopped).is_err());
    }
}

//! Reconstruct one-step test scheduling from the journal. A failure can
//! select the first file of the immediately following edit only. It never
//! approves a guest run, carries a verdict, or changes the test inventory.
use super::*;
use std::collections::BTreeMap;

#[derive(Default)]
pub(super) struct Orders {
    failed: BTreeMap<String, u8>,
    first: BTreeMap<String, u8>,
}

impl Orders {
    pub(super) fn checked(&mut self, revision: &str, retry: Option<u8>) -> Result<()> {
        if let Some(number) = retry
            && (!(2..=4).contains(&number)
                || self.failed.insert(revision.to_owned(), number).is_some())
        {
            return Err(damaged());
        }
        Ok(())
    }

    pub(super) fn advance(&mut self, prior: &str, revision: &str) {
        if let Some(number) = self.failed.get(prior) {
            self.first.insert(revision.to_owned(), *number);
        }
    }

    pub(super) fn member(&self, revision: &str, slot: usize) -> Option<usize> {
        // The exact contract is in the prepared receipt. A shorter valid
        // suite has the same relative order as this four-member bound.
        contract::test_order(4, self.first.get(revision).copied())?
            .get(slot)
            .copied()
    }

    pub(super) fn valid(&self, r: &Receipt, attempts: &BTreeMap<String, Vec<String>>) -> bool {
        if r.first_tests != self.first {
            return false;
        }
        if !r.limits.retry_first {
            return self.failed.is_empty() && self.first.is_empty();
        }
        let Some(f) = &r.frozen else { return false };
        if !r.limits.fail_fast
            || !matches!(r.intent.as_str(), "fix" | "run" | "chat")
            || f.plan.members() < 2
        {
            return false;
        }
        self.failed.iter().all(|(revision, &number)| {
            let i = usize::from(number) - 1;
            revision != &r.scope.revision
                && f.plan.member(i).is_some()
                && f.guest_digest(i, revision).is_some_and(|request| {
                    attempts
                        .get(revision)
                        .is_some_and(|rows| rows.contains(&request))
                })
        })
    }

    pub(super) fn consistent(&self, r: &Receipt, evidence: &Evidence) -> bool {
        if evidence.tested_first != evidence.stopped_after.and(r.first_test(&evidence.revision)) {
            return false;
        }
        if !r.limits.retry_first {
            return true;
        }
        let Some(f) = &r.frozen else { return false };
        let base = evidence.revision == r.scope.revision;
        f.grade(evidence, &evidence.revision, base, r.before.as_ref())
            .is_ok_and(|grade| {
                f.failed_regression(&grade) == self.failed.get(&evidence.revision).copied()
            })
    }
}

impl Receipt {
    pub fn first_test(&self, revision: &str) -> Option<u8> {
        self.first_tests.get(revision).copied()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_next_edited_revision_moves_the_recorded_member() {
        let mut plan = Orders::default();
        plan.checked("base", None).unwrap();
        plan.advance("base", "first");
        plan.checked("first", Some(3)).unwrap();
        plan.advance("first", "second");
        plan.checked("second", None).unwrap();
        plan.advance("second", "third");
        plan.checked("third", Some(4)).unwrap();
        plan.advance("third", "fourth");
        let members = |r| {
            (0..4)
                .map(|i| plan.member(r, i).unwrap())
                .collect::<Vec<_>>()
        };
        assert_eq!(members("first"), [0, 1, 2, 3]);
        assert_eq!(members("second"), [2, 0, 1, 3]);
        assert_eq!(members("third"), [0, 1, 2, 3]);
        assert_eq!(members("fourth"), [3, 0, 1, 2]);
        assert!(plan.member("second", 4).is_none());
        assert!(plan.checked("first", Some(4)).is_err());
        for invalid in [0, 1, 5, 255] {
            assert!(Orders::default().checked("new", Some(invalid)).is_err());
        }
    }

    #[test]
    fn launcher_effect_binds_the_actual_order_and_revision() {
        let frozen = Frozen {
            plan: Contract::Suite {
                entry: "test.py".into(),
                regressions: vec!["test_b.py".into(), "test_c.py".into()],
            },
            id: "a".repeat(64),
            answered: None,
            identity: "b".repeat(64),
            path: None,
        };
        let ids: std::collections::BTreeSet<_> = [None, Some(2), Some(3)]
            .into_iter()
            .map(|first| frozen.ordered_group_digest("one", first).unwrap())
            .collect();
        assert_eq!(ids.len(), 3);
        assert!(ids.contains(&frozen.group_digest("one").unwrap()));
        assert!(!ids.contains(&frozen.ordered_group_digest("two", Some(3)).unwrap()));
        assert!(frozen.ordered_group_digest("one", Some(4)).is_none());
    }
}

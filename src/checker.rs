//! The trusted side of the contract. Never take expectations, test selectors,
//! statuses or skip counts from a candidate or from an inference provider.
use crate::problem::{Problem, Result, Status, digest, hash_json};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};

pub const NAME: &str = "stale-link";
pub const VERSION: &str = "stale-link/1";
pub const TOTAL: usize = 44;
pub const ORIGIN: &str = "Revision 2 witness and independent Rust graph oracle";
pub const POLICY: &str = "bolt.local-fixture/1";

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, ValueEnum, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Language {
    #[default]
    #[value(alias = "py")]
    Python,
    #[value(alias = "js")]
    Javascript,
    #[value(alias = "ts")]
    Typescript,
}
impl Language {
    pub const ALL: [Self; 3] = [Self::Python, Self::Javascript, Self::Typescript];
    pub fn source(self) -> &'static str {
        match self {
            Self::Python => include_str!("../examples/python/graph.py"),
            Self::Javascript => include_str!("../examples/javascript/graph.js"),
            Self::Typescript => include_str!("../examples/typescript/graph.ts"),
        }
    }
    pub fn file(self) -> &'static str {
        match self {
            Self::Python => "graph.py",
            Self::Javascript => "graph.js",
            Self::Typescript => "graph.ts",
        }
    }
    pub fn codec(self) -> &'static str {
        match self {
            Self::Python => "py",
            Self::Javascript => "js",
            Self::Typescript => "ts",
        }
    }
    pub fn runtime(self) -> &'static str {
        match self {
            Self::Python => "py",
            _ => "js",
        }
    }
    pub fn correct_patch(self) -> &'static str {
        match self {
            Self::Python => include_str!("../examples/python/correct.patch"),
            Self::Javascript => include_str!("../examples/javascript/correct.patch"),
            Self::Typescript => include_str!("../examples/typescript/correct.patch"),
        }
    }
    pub fn wrong_patch(self) -> &'static str {
        match self {
            Self::Python => include_str!("../examples/python/clear-all.patch"),
            Self::Javascript => include_str!("../examples/javascript/clear-all.patch"),
            Self::Typescript => include_str!("../examples/typescript/clear-all.patch"),
        }
    }
    pub fn both_removed_patch(self) -> &'static str {
        match self {
            Self::Python => include_str!("../examples/python/both-removed.patch"),
            Self::Javascript => include_str!("../examples/javascript/both-removed.patch"),
            Self::Typescript => include_str!("../examples/typescript/both-removed.patch"),
        }
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub enum Vertex {
    A,
    B,
    C,
    D,
    E,
    Z,
}
pub type Link = [Vertex; 2];

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Case {
    pub id: u32,
    pub links: Vec<Link>,
    pub removed: Vec<Vertex>,
}
impl Case {
    pub fn expected(&self) -> Vec<Link> {
        self.links
            .iter()
            .filter(|edge| !edge.iter().any(|v| self.removed.contains(v)))
            .copied()
            .collect()
    }
    fn defective(&self) -> Vec<Link> {
        self.links
            .iter()
            .filter(|edge| !self.removed.contains(&edge[0]))
            .copied()
            .collect()
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Observation {
    pub id: u32,
    pub output: Vec<Link>,
    pub previous: Vec<Link>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Mismatch {
    pub id: u32,
    pub criterion: String,
    pub links: Vec<Link>,
    pub removed: Vec<Vertex>,
    pub expected: Vec<Link>,
    pub actual: Vec<Link>,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Evidence {
    pub revision: String,
    pub contract: String,
    pub runner: String,
    pub phase: Phase,
    pub observation_digest: String,
    pub rows: Vec<Observation>,
    pub passed: usize,
    pub contradicted: Vec<u32>,
    pub first_failure: Option<Mismatch>,
    pub previous_unchanged: bool,
    pub reproduced: bool,
}
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Phase {
    Baseline,
    Candidate,
}

#[derive(Debug)]
pub struct Frozen {
    pub id: String,
    pub cases: Vec<Case>,
    pub runner: String,
}
impl Frozen {
    pub fn new(runner: &str) -> Self {
        let cases = inventory();
        let expected: Vec<_> = cases.iter().map(Case::expected).collect();
        let id = digest(
            VERSION,
            &[
                POLICY.as_bytes(),
                runner.as_bytes(),
                include_bytes!("checker.rs"),
                include_bytes!("edits.rs"),
                include_bytes!("guest.rs"),
                include_bytes!("receipt.rs"),
                include_bytes!("engine.rs"),
                include_bytes!("source.rs"),
                include_bytes!("store.rs"),
                include_bytes!("runtime.rs"),
                include_bytes!("problem.rs"),
                include_bytes!("main.rs"),
                include_bytes!("ui.rs"),
                include_bytes!("sink.rs"),
                include_bytes!("bundle.rs"),
                include_bytes!("preview.rs"),
                include_bytes!("../Cargo.toml"),
                include_bytes!("../Cargo.lock"),
                &serde_json::to_vec(&(&cases, expected)).unwrap(),
            ],
        );
        Self {
            id,
            cases,
            runner: runner.into(),
        }
    }
    pub fn grade(&self, phase: Phase, revision: &str, rows: Vec<Observation>) -> Result<Evidence> {
        if rows.len() != self.cases.len() || rows.iter().zip(&self.cases).any(|(r, c)| r.id != c.id)
        {
            return Err(Problem::partial(
                "The check inventory is incomplete, reordered or duplicated. No assertion was certified.",
            ));
        }
        let mut contradicted = Vec::new();
        let mut first_failure = None;
        let mut previous_unchanged = true;
        let mut reproduced = true;
        for (row, case) in rows.iter().zip(&self.cases) {
            let expected = case.expected();
            previous_unchanged &= row.previous == case.links;
            reproduced &= row.output == case.defective() && row.previous == case.links;
            let mismatch = if row.output != expected {
                Some((
                    "preserve exactly the surviving directed links",
                    expected,
                    &row.output,
                ))
            } else if row.previous != case.links {
                Some((
                    "leave the previous map unchanged",
                    case.links.clone(),
                    &row.previous,
                ))
            } else {
                None
            };
            if let Some((criterion, expected, actual)) = mismatch {
                contradicted.push(row.id);
                if first_failure.is_none() {
                    first_failure = Some(Mismatch {
                        id: row.id,
                        criterion: criterion.into(),
                        links: case.links.clone(),
                        removed: case.removed.clone(),
                        expected,
                        actual: actual.clone(),
                    });
                }
            }
        }
        reproduced &= contradicted.first() == Some(&0);
        Ok(Evidence {
            revision: revision.into(),
            contract: self.id.clone(),
            runner: self.runner.clone(),
            phase,
            observation_digest: hash_json("bolt.observations/1", &rows),
            passed: rows.len() - contradicted.len(),
            rows,
            contradicted,
            first_failure,
            previous_unchanged,
            reproduced,
        })
    }
    pub fn require_current(&self, e: &Evidence, phase: Phase, revision: &str) -> Result<()> {
        if e.phase != phase
            || e.revision != revision
            || e.contract != self.id
            || e.runner != self.runner
        {
            return Err(Problem::stale(
                "Evidence belongs to another revision, contract, runner or phase.",
            ));
        }
        if self.grade(phase, revision, e.rows.clone())? != *e {
            return Err(Problem::recovery(
                "Stored observations and verdict disagree.",
            ));
        }
        Ok(())
    }
    pub fn decide(
        &self,
        base_id: &str,
        base: &Evidence,
        candidate_id: &str,
        candidate: &Evidence,
    ) -> Result<()> {
        self.require_current(base, Phase::Baseline, base_id)?;
        self.require_current(candidate, Phase::Candidate, candidate_id)?;
        if !base.reproduced || base_id == candidate_id {
            return Err(Problem::partial(
                "The original stale-link failure was not reproduced on a distinct base.",
            ));
        }
        if !candidate.contradicted.is_empty() {
            return Err(Problem::new(
                Status::Failed,
                "A required witness contradicted the patch.",
            ));
        }
        Ok(())
    }
}

fn inventory() -> Vec<Case> {
    use Vertex::*;
    let mut out = Vec::with_capacity(TOTAL);
    let mut add = |links: &[Link], removed: &[Vertex]| {
        out.push(Case {
            id: out.len() as u32,
            links: links.into(),
            removed: removed.into(),
        });
    };
    let report = [[A, B], [A, C], [B, A]];
    add(&report, &[B]);
    add(&report, &[]);
    add(&[], &[]);
    add(&[], &[B]);
    add(&report, &[Z]);
    add(&[[B, B], [A, A], [A, A], [C, B]], &[B]);
    add(&[[C, A], [A, B], [C, A], [B, A], [A, C]], &[B, B]);
    add(&[[B, C], [D, E], [E, A], [A, D], [C, C], [D, E]], &[A, C]);
    for a in [A, B, C] {
        for b in [A, B, C] {
            let links = [[a, b], [b, a], [D, E], [a, b]];
            for gone in [&[A][..], &[B], &[C], &[A, B, C]] {
                add(&links, gone);
            }
        }
    }
    assert_eq!(out.len(), TOTAL);
    out
}

pub fn show_links(links: &[Link]) -> String {
    if links.is_empty() {
        return "∅".into();
    }
    links
        .iter()
        .take(8)
        .map(|[a, b]| format!("{a:?}{b:?}"))
        .collect::<Vec<_>>()
        .join(" ")
}

#[cfg(test)]
mod tests {
    use super::*;
    fn observations(f: &Frozen, baseline: bool) -> Vec<Observation> {
        f.cases
            .iter()
            .map(|c| Observation {
                id: c.id,
                previous: c.links.clone(),
                output: if baseline {
                    c.defective()
                } else {
                    c.expected()
                },
            })
            .collect()
    }
    #[test]
    fn witness_and_full_inventory() {
        let f = Frozen::new("lab");
        let before = f
            .grade(Phase::Baseline, "rev1", observations(&f, true))
            .unwrap();
        let after = f
            .grade(Phase::Candidate, "rev2", observations(&f, false))
            .unwrap();
        assert_eq!(show_links(&before.rows[0].output), "AB AC");
        assert_eq!(show_links(&after.rows[0].output), "AC");
        assert_eq!(after.passed, 44);
        assert!(f.decide("rev1", &before, "rev2", &after).is_ok());
        assert_eq!(
            f.decide("rev1", &before, "rev3", &after)
                .unwrap_err()
                .status,
            Status::Stale
        );
        assert!(
            Frozen::new("other")
                .decide("rev1", &before, "rev2", &after)
                .is_err()
        );
        let mut missing = after.rows.clone();
        missing.pop();
        assert!(f.grade(Phase::Candidate, "rev2", missing).is_err());
        let mut swapped = after.rows.clone();
        swapped.swap(2, 3);
        assert!(f.grade(Phase::Candidate, "rev2", swapped).is_err());
        let mut fake = before.clone();
        fake.passed = TOTAL;
        assert!(f.require_current(&fake, Phase::Baseline, "rev1").is_err());
    }
    #[test]
    fn clear_all_and_mutation_are_independently_wrong() {
        let f = Frozen::new("lab");
        let before = f
            .grade(Phase::Baseline, "before", observations(&f, true))
            .unwrap();
        for mutate in [true, false] {
            let mut rows = observations(&f, false);
            if mutate {
                rows[0].previous.clear()
            } else {
                for row in &mut rows {
                    row.output.clear()
                }
            }
            let candidate = f.grade(Phase::Candidate, "after", rows).unwrap();
            assert_eq!(candidate.first_failure.as_ref().unwrap().id, 0);
            assert_eq!(
                f.decide("before", &before, "after", &candidate)
                    .unwrap_err()
                    .status,
                Status::Failed
            );
        }
    }
}

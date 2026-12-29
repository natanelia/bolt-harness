//! Frozen acceptance examples supplied by the operator. Only the input
//! arguments travel to a VM. A model may not register a new check or verdict.
mod suite;
pub(crate) mod witness;
pub(crate) use suite::{test_name, test_order};
#[cfg(test)]
mod tests;
use crate::{
    guest::{self, Request, ResponseBody, Row},
    problem::{Problem, Result, digest, hash_json},
    source::{self, Files},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    path::{Path, PathBuf},
};

pub const REQUIRED: &str = "required";
pub const POLICY: &str = "bolt.explicit-scope/1";
const MAX_CONTRACT: usize = 32 * 1024;

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Purpose {
    #[default]
    Repair,
    Feature,
    Equivalence,
}

impl Purpose {
    fn repair(&self) -> bool {
        *self == Self::Repair
    }
    pub fn name(self) -> &'static str {
        match self {
            Self::Repair => "repair",
            Self::Feature => "feature",
            Self::Equivalence => "equivalence on examples",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, tag = "kind", rename_all = "snake_case")]
pub enum Contract {
    Function {
        entry: String,
        function: String,
        cases: Vec<Call>,
        #[serde(default, skip_serializing_if = "Purpose::repair")]
        purpose: Purpose,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        structure: Vec<Count>,
    },
    Suite {
        entry: String,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        regressions: Vec<String>,
    },
    Text {
        cases: Vec<Count>,
    },
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Call {
    pub name: String,
    pub args: Vec<Value>,
    pub before: Value,
    pub after: Value,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Count {
    pub name: String,
    pub path: String,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "provided"
    )]
    pub literal: Option<String>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "provided"
    )]
    measure: Option<Measure>,
    pub before: u32,
    pub after: u32,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Measure {
    Presence,
}

// An absent key is optional. An explicit null is not a selector.
fn provided<'de, D: serde::Deserializer<'de>, T: Deserialize<'de>>(
    d: D,
) -> std::result::Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

impl Count {
    pub fn verifier(&self) -> &'static str {
        if self.measure.is_some() {
            "host file presence"
        } else {
            "host literal count"
        }
    }
    fn input(&self) -> Value {
        match &self.literal {
            Some(literal) => json!({"path":self.path, "literal":literal}),
            None => json!({"path":self.path,"measure":self.measure}),
        }
    }
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Frozen {
    pub path: Option<PathBuf>,
    pub identity: String,
    pub id: String,
    pub plan: Contract,
    /// 1-based index of the one expectation supplied separately by the operator.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub answered: Option<usize>,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Evidence {
    pub revision: String,
    pub contract: String,
    pub observed: ResponseBody,
    // Only set by the controller on an independently observed mismatch.
    // A guest ResponseBody cannot select this disposition.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub host_rejection: bool,
    // Number of fully observed test files before a controller decision
    // to reject a candidate. Never inferred from a short guest response.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stopped_after: Option<u8>,
    // A shortened attempt can start with a specific regression. One-based,
    // in the frozen order. Complete groups always use canonical row order.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tested_first: Option<u8>,
}

/// A one-use measurement on a sealed revision. Successful measurements are
/// joined to a full guest result in memory and never reused across checks.
pub struct Structure {
    revision: String,
    contract: String,
    rows: Vec<Row>,
    mismatch: bool,
}

impl Structure {
    pub fn rejection(&self) -> Option<Evidence> {
        self.mismatch.then(|| Evidence {
            revision: self.revision.clone(),
            contract: self.contract.clone(),
            host_rejection: true,
            stopped_after: None,
            tested_first: None,
            observed: ResponseBody {
                error: None,
                line: None,
                rows: self.rows.clone(),
            },
        })
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Grade {
    pub revision: String,
    pub contract: String,
    pub check: String,
    pub baseline: bool,
    pub observed_digest: String,
    pub total: usize,
    pub passed: usize,
    pub failures: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub not_run: Vec<String>,
    pub example: Value,
    pub skips: u8,
}

impl Grade {
    pub fn complete_pass(&self) -> bool {
        self.total > 0
            && self.passed == self.total
            && self.skips == 0
            && self.not_run.is_empty()
            && self.failures.is_empty()
    }
}

pub fn checker_id() -> String {
    static ID: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    ID.get_or_init(|| {
        digest(
            "bolt.checker/2",
            &[
                POLICY.as_bytes(),
                guest::PROFILE.as_bytes(),
                guest::IMAGE.as_bytes(),
                env!("NYMCODE_CHECKER_SOURCES").as_bytes(),
            ],
        )
    })
    .clone()
}
fn identifier(name: &str) -> bool {
    (1..=80).contains(&name.len())
        && name.as_bytes()[0].is_ascii_alphabetic()
        && name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
}
fn name_ok(name: &str) -> bool {
    (1..=80).contains(&name.len())
        && name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"-_. ".contains(&c))
}
fn compact(v: &Value) -> Result<()> {
    let encoded =
        serde_json::to_string(v).map_err(|_| Problem::partial("Unsupported non-JSON output."))?;
    if encoded.len() > 2048 {
        return Err(Problem::exhausted("A test value exceeds 2 KiB."));
    }
    source::safe_text(&encoded)
}
impl Contract {
    pub fn vm(&self) -> bool {
        !matches!(self, Self::Text { .. })
    }
    pub fn label(&self) -> &'static str {
        if self.counts().0.iter().any(|c| c.measure.is_some()) {
            return if self.vm() {
                "function examples · offline guest · host comparison and source checks"
            } else {
                "file presence and selected text checks · no code execution"
            };
        }
        match self {
            Self::Function {
                purpose: Purpose::Feature,
                ..
            } => "feature examples · offline guest · host comparison",
            Self::Function {
                purpose: Purpose::Equivalence,
                ..
            } => {
                "equivalence on supplied examples · offline guest · host comparison and literal counts"
            }
            Self::Function { .. } => "function examples · offline guest · host comparison",
            Self::Suite { regressions, .. } if !regressions.is_empty() => {
                "Required test group · fresh guests · in-process reports"
            }
            Self::Suite { entry, .. } if entry.ends_with(".py") => {
                "Python unittest · in-process evidence · frozen inventory"
            }
            Self::Suite { .. } => "Node test · in-process evidence · frozen inventory",
            Self::Text { .. } => "exact literal counts only · no code execution",
        }
    }
    pub fn describe(&self) -> Value {
        match self {
            Self::Function {
                entry,
                function,
                cases,
                purpose,
                structure,
            } => json!({"kind":"function","entry":entry,"function":function,"purpose":purpose,
                "structure":structure.iter().map(|c| &c.name).collect::<Vec<_>>(),
                "cases":cases.iter().map(|c|&c.name).collect::<Vec<_>>(),"arguments_must_survive":true}),
            Self::Suite { entry, regressions } => {
                json!({"kind":"suite","entry":entry,"regressions":regressions,"expected":"one existing assertion fails initially in the primary file, all regressions pass on both revisions, identical inventory, no skips","evidence":"in-process"})
            }
            Self::Text { cases } => json!({"kind":"text","cases":cases}),
        }
    }
    fn counts(&self) -> (&[Count], usize) {
        match self {
            Self::Function {
                cases, structure, ..
            } => (structure, cases.len()),
            Self::Text { cases } => (cases, 0),
            Self::Suite { .. } => (&[], 0),
        }
    }

    pub fn check_scope(&self, scope: &source::Scope) -> Result<()> {
        if let Self::Function { entry, .. } = self
            && scope
                .entries
                .get(entry)
                .is_some_and(source::Entry::removable)
        {
            return Err(Problem::blocked(
                "The required function entry cannot be removed.",
            ));
        }
        for c in self.counts().0 {
            let entry = scope
                .entries
                .get(&c.path)
                .ok_or_else(|| Problem::blocked("Missing source for a required check."))?;
            if c.before != c.after && !entry.writable {
                return Err(Problem::blocked(
                    "A changed source check requires an explicitly editable path.",
                ));
            }
            if c.literal.is_some() && entry.removable() {
                return Err(Problem::blocked(
                    "Use a presence check on a deletion target. A missing file cannot supply a literal count.",
                ));
            }
            if c.measure.is_some()
                && c.before != c.after
                && !((!entry.manifest.present && c.after == 1)
                    || (entry.removable() && c.after == 0))
            {
                return Err(Problem::blocked(
                    "A presence change needs the matching file operation grant.",
                ));
            }
        }
        Ok(())
    }

    fn validate(&self, files: &Files) -> Result<()> {
        let mut n = BTreeSet::new();
        let mut register = |name: &str| -> Result<()> {
            if !name_ok(name) || !n.insert(name.to_owned()) {
                return Err(Problem::blocked(
                    "Check names must be unique, short and printable.",
                ));
            }
            Ok(())
        };
        let (counts, offset) = self.counts();
        if offset + counts.len() > 32 {
            return Err(Problem::blocked(
                "Supply at most 32 checks including structural counts.",
            ));
        }
        let mut sites = BTreeSet::new();
        for c in counts {
            if !files.contains_key(&c.path)
                || !match (&c.literal, c.measure) {
                    (Some(s), None) => (1..=256).contains(&s.len()),
                    (None, Some(Measure::Presence)) => c.before <= 1 && c.after <= 1,
                    _ => false,
                }
                || !sites.insert((&c.path, &c.literal))
            {
                return Err(Problem::blocked(
                    "Select a distinct 1–256 byte literal or measure presence (0 or 1) on an approved path.",
                ));
            }
            register(&c.name)?;
        }
        let (changed, total) = match self {
            Self::Function {
                entry,
                function,
                cases,
                purpose,
                ..
            } => {
                let ext = entry.rsplit_once('.').map(|p| p.1);
                if !files.contains_key(entry)
                    || !identifier(function)
                    || !matches!(
                        ext,
                        Some("py" | "js" | "ts" | "cjs" | "mjs" | "mts" | "cts")
                    )
                {
                    return Err(Problem::blocked(
                        "Select a Python, JavaScript or TypeScript entry module and a named function.",
                    ));
                }
                let mut inputs = BTreeSet::new();
                for c in cases {
                    if c.args.len() > 16 || !inputs.insert(hash_json("bolt.input/1", &c.args)) {
                        return Err(Problem::blocked(
                            "Cases require distinct arguments with at most 16 parameters.",
                        ));
                    }
                    compact(&json!(c.args))?;
                    compact(&c.before)?;
                    compact(&c.after)?;
                    register(&c.name)?;
                }
                let changed = cases.iter().filter(|c| c.before != c.after).count();
                if *purpose == Purpose::Equivalence {
                    if cases.len() < 2
                        || changed != 0
                        || !counts.iter().any(|c| c.before != c.after)
                    {
                        return Err(Problem::blocked(
                            "Equivalence needs at least two distinct preserved function examples and a changed structural count.",
                        ));
                    }
                    return Ok(());
                }
                (changed, cases.len())
            }
            Self::Suite { entry, regressions } => {
                if regressions.len() > 3 {
                    return Err(Problem::blocked(
                        "Choose at most three additional regression files.",
                    ));
                }
                let mut distinct = BTreeSet::new();
                for path in std::iter::once(entry).chain(regressions) {
                    if !distinct.insert(path.to_ascii_lowercase()) {
                        return Err(Problem::blocked("Each test file must appear only once."));
                    }
                    suite::validate(path, files)?;
                }
                return Ok(());
            }
            Self::Text { cases } => (
                cases.iter().filter(|c| c.before != c.after).count(),
                cases.len(),
            ),
        };
        if changed == 0 || changed == total {
            return Err(Problem::blocked(
                "Supply 2–32 examples, including an intended change and an adjacent behavior to preserve.",
            ));
        }
        Ok(())
    }
    pub fn has_structure(&self) -> bool {
        matches!(self, Self::Function { structure, .. } if !structure.is_empty())
    }
    pub fn members(&self) -> usize {
        match self {
            Self::Text { .. } => 0,
            Self::Function { .. } => 1,
            Self::Suite { regressions, .. } => regressions.len() + 1,
        }
    }
    pub fn member(&self, index: usize) -> Option<&str> {
        if let Self::Suite { entry, regressions } = self {
            std::iter::once(entry)
                .chain(regressions)
                .nth(index)
                .map(String::as_str)
        } else {
            None
        }
    }
    pub fn adapter(&self, index: usize) -> Option<(&'static str, &'static str)> {
        self.member(index).map(suite::adapter)
    }
    pub fn limitation(&self) -> &'static str {
        if self.counts().0.iter().any(|c| c.measure.is_some()) {
            return if self.vm() {
                "Supplied function examples and selected source checks only. Calls share a guest process. No general equivalence or project suite."
            } else {
                "Selected paths and literal counts only. Presence includes empty files. No project code executed."
            };
        }
        match self {
            Self::Suite { regressions, .. } if !regressions.is_empty() => {
                "Selected test files only. Each uses a fresh isolated guest. Project code can influence in-process evidence. No static type check or hidden suite."
            }
            Self::Suite { .. } => {
                "Selected test file only. In-process observations can be influenced by project code. No other project tests were run."
            }
            Self::Function { structure, .. } if !structure.is_empty() => {
                "Supplied function examples and exact literal counts only. Calls share a guest process. Literal counts include comments and strings. No general equivalence or project suite."
            }
            Self::Function { .. } => {
                "Supplied examples only. Calls share a guest process. Host compares typed outputs. No general project suite."
            }
            Self::Text { .. } => "Literal counts only. No project code executed.",
        }
    }
    pub fn request(&self, index: usize) -> Option<Request> {
        if index >= self.members() {
            return None;
        }
        match self {
            Self::Function {
                entry,
                function,
                cases,
                ..
            } => Some(Request {
                entry: entry.clone(),
                function: function.clone(),
                inputs: cases.iter().map(|c| c.args.clone()).collect(),
            }),
            Self::Suite { .. } => Some(Request {
                entry: self.adapter(index)?.0.into(),
                function: "run_suite".into(),
                inputs: vec![vec![json!(self.member(index)?)]],
            }),
            Self::Text { .. } => None,
        }
    }
    fn count_rows(&self, scope: &source::Scope, files: &Files) -> Result<Vec<Row>> {
        let (cases, offset) = self.counts();
        let mut rows = Vec::with_capacity(cases.len());
        for (id, c) in cases.iter().enumerate() {
            let file = files
                .get(&c.path)
                .ok_or_else(|| Problem::stale("A text check lost an input."))?;
            let value = if let Some(literal) = &c.literal {
                file.matches(literal).count()
            } else {
                let entry = scope
                    .entries
                    .get(&c.path)
                    .ok_or_else(|| Problem::stale("A presence check lost its scope."))?;
                usize::from(entry.present(file))
            };
            rows.push(Row {
                id: id + offset,
                kind: "return".into(),
                value: json!(value),
                after: vec![],
            });
        }
        Ok(rows)
    }
    pub fn observe_text(&self, scope: &source::Scope, files: &Files) -> Result<ResponseBody> {
        if self.vm() {
            return Err(Problem::blocked("This check needs an isolated guest."));
        }
        Ok(ResponseBody {
            error: None,
            line: None,
            rows: self.count_rows(scope, files)?,
        })
    }
    pub fn host_rows_match(
        &self,
        scope: &source::Scope,
        files: &Files,
        ev: &Evidence,
    ) -> Result<bool> {
        match self {
            Self::Text { .. } => {
                Ok(!ev.host_rejection && self.observe_text(scope, files)? == ev.observed)
            }
            Self::Function { cases, .. } => {
                let start = if ev.host_rejection { 0 } else { cases.len() };
                Ok(
                    ev.observed.rows.get(start..)
                        == Some(self.count_rows(scope, files)?.as_slice()),
                )
            }
            Self::Suite { .. } => Ok(!ev.host_rejection),
        }
    }
}

impl Frozen {
    pub fn load(path: &Path, files: &Files, expected: Option<&str>) -> Result<Self> {
        let path =
            std::path::absolute(path).map_err(|e| Problem::io("Invalid contract path", e))?;
        let text = source::external(&path, MAX_CONTRACT)?;
        let identity = digest("bolt.contract-file/1", &[text.as_bytes()]);
        let (plan, answered) = witness::parse(&text, &identity, expected)?;
        if matches!(plan, Contract::Suite { .. }) {
            return Err(Problem::blocked("Use --test for a selected suite."));
        }
        plan.validate(files)?;
        let id = hash_json("bolt.contract/1", &(&identity, checker_id(), &plan));
        Ok(Self {
            path: Some(path),
            answered,
            identity,
            id,
            plan,
        })
    }
    pub fn failed_regression(&self, grade: &Grade) -> Option<u8> {
        if grade.baseline || grade.failures.is_empty() || grade.contract != self.id {
            return None;
        }
        let path = grade.example["path"].as_str()?;
        (1..self.plan.members())
            .find(|&i| self.plan.member(i) == Some(path))
            .map(|i| (i + 1) as u8)
    }

    pub fn group_digest(&self, revision: &str) -> Option<String> {
        self.ordered_group_digest(revision, None)
    }
    pub fn ordered_group_digest(&self, revision: &str, first: Option<u8>) -> Option<String> {
        let count = self.plan.members();
        if !(2..=4).contains(&count) {
            return None;
        }
        let py = self.plan.member(0)?.ends_with(".py");
        let mut requests = Vec::with_capacity(count);
        for i in test_order(count, first)? {
            if self.plan.member(i)?.ends_with(".py") != py {
                return None;
            }
            requests.push(self.guest_digest(i, revision)?);
        }
        Some(hash_json(
            "bolt.guest-group/1",
            &(&self.id, revision, requests, guest::IMAGE),
        ))
    }

    /// The task may reuse an empty, stopped container. Every invocation
    /// still has a distinct intent bound to its own revision and inputs.
    pub fn task_digest(&self, base: &str, runs: u8) -> Option<String> {
        let members = self.plan.members();
        if !(1..=4).contains(&members)
            || !(members..=36).contains(&usize::from(runs))
            || !usize::from(runs).is_multiple_of(members)
        {
            return None;
        }
        let python = self.plan.request(0)?.entry.ends_with(".py");
        for member in 1..members {
            if self.plan.request(member)?.entry.ends_with(".py") != python {
                return None;
            }
        }
        Some(hash_json(
            "bolt.task-launcher/1",
            &(
                &self.id,
                base,
                guest::IMAGE,
                guest::PROFILE,
                python,
                members,
                runs,
            ),
        ))
    }

    pub fn guest_digest(&self, index: usize, revision: &str) -> Option<String> {
        let task = self.plan.request(index)?;
        Some(hash_json(
            "bolt.guest/1",
            &(&task, revision, &self.id, guest::IMAGE),
        ))
    }
    pub fn current(&self, files: &Files) -> Result<()> {
        let actual = match (&self.path, &self.plan) {
            (Some(path), _) => Self::load(path, files, self.recorded_answer()?.as_deref()),
            (None, Contract::Suite { entry, regressions }) => {
                Self::suite(entry, regressions, files)
            }
            _ => return Err(Problem::stale("Unsupported source of check definitions.")),
        };
        if actual.as_ref().ok() != Some(self) {
            return Err(Problem::stale(
                "Contract or checker changed. Use a fresh run.",
            ));
        }
        Ok(())
    }

    pub fn structure(
        &self,
        rev: &str,
        scope: &source::Scope,
        files: &Files,
        baseline: bool,
    ) -> Result<Option<Structure>> {
        let Contract::Function { structure, .. } = &self.plan else {
            return Ok(None);
        };
        if structure.is_empty() {
            return Ok(None);
        }
        let rows = self.plan.count_rows(scope, files)?;
        let mismatch = rows
            .iter()
            .zip(structure)
            .any(|(r, c)| r.value != if baseline { c.before } else { c.after });
        Ok(Some(Structure {
            revision: rev.to_owned(),
            contract: self.id.clone(),
            rows,
            mismatch,
        }))
    }

    pub fn evidence(
        &self,
        rev: &str,
        measured: Option<Structure>,
        mut body: ResponseBody,
    ) -> Result<Evidence> {
        if let Some(error) = &body.error {
            let kind = if identifier(error) {
                error.as_str()
            } else {
                "driver error"
            };
            return Err(Problem::partial(format!(
                "The module did not produce a complete check inventory ({kind}{}).",
                body.line
                    .map(|line| format!(" on line {line}"))
                    .unwrap_or_default()
            )));
        }
        if let Contract::Function { cases, .. } = &self.plan {
            // Only the host may provide structural observations. A missing
            // call must never be recovered by consuming a count in its place.
            if body.line.is_some()
                || body.rows.len() != cases.len()
                || body.rows.iter().enumerate().any(|(i, row)| i != row.id)
            {
                return Err(Problem::partial(
                    "Incomplete or out-of-order function observation inventory.",
                ));
            }
        }
        match (&self.plan, measured) {
            (Contract::Function { structure, .. }, Some(measurement))
                if measurement.revision == rev
                    && measurement.contract == self.id
                    && measurement.rows.len() == structure.len() =>
            {
                body.rows.extend(measurement.rows);
            }
            (Contract::Function { structure, .. }, None) if structure.is_empty() => (),
            (Contract::Suite { .. } | Contract::Text { .. }, None) => (),
            _ => return Err(Problem::stale("Missing or mismatched source observations.")),
        }
        if body.rows.len() > 32 || serde_json::to_vec(&body).unwrap().len() > 48 * 1024 {
            return Err(Problem::exhausted(
                "The observation set exceeds the guest allowance.",
            ));
        }
        for row in &body.rows {
            if matches!(self.plan, Contract::Suite { .. }) {
                source::safe_text(&row.value.to_string())?;
            } else {
                compact(&row.value)?;
            }
            compact(&json!(row.after))?;
        }
        Ok(Evidence {
            revision: rev.into(),
            contract: self.id.clone(),
            observed: body,
            host_rejection: false,
            stopped_after: None,
            tested_first: None,
        })
    }

    pub fn grade(
        &self,
        ev: &Evidence,
        revision: &str,
        baseline: bool,
        previous: Option<&Evidence>,
    ) -> Result<Grade> {
        if ev.revision != revision || ev.contract != self.id {
            return Err(Problem::stale(
                "Evidence was collected for another contract or revision.",
            ));
        }
        if (ev.stopped_after.is_some() || ev.tested_first.is_some())
            && !matches!(&self.plan, Contract::Suite { .. })
        {
            return Err(Problem::partial("Unexpected shortened test inventory."));
        }
        let not_run = match &self.plan {
            _ if !ev.host_rejection => Vec::new(),
            Contract::Function {
                cases, structure, ..
            } if !structure.is_empty() => cases.iter().map(|c| c.name.clone()).collect::<Vec<_>>(),
            _ => return Err(Problem::partial("Unexpected source-only rejection.")),
        };
        let total = match &self.plan {
            Contract::Function {
                cases, structure, ..
            } => cases.len() + structure.len(),
            Contract::Text { cases } => cases.len(),
            Contract::Suite { entry, regressions } => {
                return suite::group_grade(
                    entry,
                    regressions,
                    ev,
                    baseline,
                    previous,
                    self.plan.label(),
                );
            }
        };
        let body = &ev.observed;
        let missing = || {
            Problem::partial(
                "Missing, repeated or invalid check observations. No result was certified.",
            )
        };
        if body.error.is_some() || body.line.is_some() || body.rows.len() + not_run.len() != total {
            return Err(missing());
        }
        let mut failures = vec![];
        let mut example = None;
        let (counts, offset) = self.plan.counts();
        let equivalence = matches!(
            self.plan,
            Contract::Function {
                purpose: Purpose::Equivalence,
                ..
            }
        );
        for (slot, row) in body.rows.iter().enumerate() {
            let i = slot + not_run.len();
            if row.id != i
                || (i >= offset && (!row.after.is_empty() || row.value.as_u64().is_none()))
            {
                return Err(missing());
            }
            let actual = match row.kind.as_str() {
                "return" => {
                    if row.value.get("$throws").is_some() {
                        return Err(missing());
                    }
                    row.value.clone()
                }
                "throw" if i < offset && row.value.as_str().is_some_and(identifier) => {
                    json!({"$throws":row.value})
                }
                _ => return Err(missing()),
            };
            let (name, inputs, before, after, unchanged) = match &self.plan {
                Contract::Function { cases, .. } if i < offset => {
                    let c = &cases[i];
                    (
                        &c.name,
                        json!(c.args),
                        c.before.clone(),
                        c.after.clone(),
                        row.after == c.args,
                    )
                }
                Contract::Suite { .. } => unreachable!(),
                Contract::Function { .. } | Contract::Text { .. } => {
                    let c = &counts[i - offset];
                    (
                        &c.name,
                        c.input(),
                        json!(c.before),
                        json!(c.after),
                        row.after.is_empty(),
                    )
                }
            };
            let matches = actual
                == if baseline {
                    before.clone()
                } else {
                    after.clone()
                }
                && unchanged;
            let first_bad = !matches && failures.is_empty();
            if !matches {
                failures.push(name.clone());
            }
            if first_bad || (example.is_none() && (before != after || equivalence)) {
                example = Some(
                    json!({"name":name,"input":inputs,"before":before,"expected":after,"actual":actual,"arguments_unchanged":unchanged}),
                );
            }
        }
        if ev.host_rejection && failures.is_empty() {
            return Err(missing());
        }
        Ok(Grade {
            revision: revision.into(),
            contract: self.id.clone(),
            check: self.plan.label().into(),
            baseline,
            total,
            observed_digest: hash_json("bolt.observations/1", body),
            passed: body.rows.len() - failures.len(),
            not_run,
            failures,
            skips: 0,
            example: example.ok_or_else(missing)?,
        })
    }
}

//! Frozen acceptance examples supplied by the operator. Only the input
//! arguments travel to a VM. A model may not register a new check or verdict.
mod suite;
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

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, tag = "kind", rename_all = "snake_case")]
pub enum Contract {
    Function {
        entry: String,
        function: String,
        cases: Vec<Call>,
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
    pub literal: String,
    pub before: u32,
    pub after: u32,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Frozen {
    pub path: Option<PathBuf>,
    pub identity: String,
    pub id: String,
    pub plan: Contract,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Evidence {
    pub revision: String,
    pub contract: String,
    pub observed: ResponseBody,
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
    pub example: Value,
    pub skips: u8,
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
                env!("BOLT_CHECKER_SOURCES").as_bytes(),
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
        match self {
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
            } => json!({"kind":"function","entry":entry,"function":function,
                "cases":cases.iter().map(|c|&c.name).collect::<Vec<_>>(),"arguments_must_survive":true}),
            Self::Suite { entry, regressions } => {
                json!({"kind":"suite","entry":entry,"regressions":regressions,"expected":"one existing assertion fails initially in the primary file, all regressions pass on both revisions, identical inventory, no skips","evidence":"in-process"})
            }
            Self::Text { cases } => json!({"kind":"text","cases":cases}),
        }
    }
    fn validate(&self, files: &Files) -> Result<()> {
        let mut n = BTreeSet::new();
        let mut changed = 0;
        let mut preserved = 0;
        let mut register = |name: &str, same: bool| -> Result<()> {
            if !name_ok(name) || !n.insert(name.to_owned()) {
                return Err(Problem::blocked(
                    "Check names must be unique, short and printable.",
                ));
            }
            if same {
                preserved += 1;
            } else {
                changed += 1;
            }
            Ok(())
        };
        match self {
            Self::Function {
                entry,
                function,
                cases,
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
                    register(&c.name, c.before == c.after)?;
                }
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
            Self::Text { cases } => {
                let mut sites = BTreeSet::new();
                for c in cases {
                    if !files.contains_key(&c.path)
                        || !(1..=256).contains(&c.literal.len())
                        || !sites.insert((&c.path, &c.literal))
                    {
                        return Err(Problem::blocked(
                            "Text checks require distinct bounded literals in approved files.",
                        ));
                    }
                    register(&c.name, c.before == c.after)?;
                }
            }
        }
        if changed == 0 || preserved == 0 || n.len() > 32 {
            return Err(Problem::blocked(
                "Supply 2–32 examples, including a failure and an adjacent behavior to preserve.",
            ));
        }
        Ok(())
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
        match self {
            Self::Suite { regressions, .. } if !regressions.is_empty() => {
                "Selected test files only. Each uses a fresh isolated guest. Project code can influence in-process evidence. No static type check or hidden suite."
            }
            Self::Suite { .. } => {
                "Selected test file only. In-process observations can be influenced by project code. No other project tests were run."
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
    pub fn observe_text(&self, files: &Files) -> Result<ResponseBody> {
        let Self::Text { cases } = self else {
            return Err(Problem::blocked("This check needs an isolated guest."));
        };
        let mut rows = vec![];
        for (id, c) in cases.iter().enumerate() {
            let file = files
                .get(&c.path)
                .ok_or_else(|| Problem::stale("A text check lost an input."))?;
            rows.push(Row {
                id,
                kind: "return".into(),
                value: json!(file.matches(&c.literal).count()),
                after: vec![],
            });
        }
        Ok(ResponseBody {
            error: None,
            line: None,
            rows,
        })
    }
}

impl Frozen {
    pub fn load(path: &Path, files: &Files) -> Result<Self> {
        let path =
            std::path::absolute(path).map_err(|e| Problem::io("Invalid contract path", e))?;
        let text = source::external(&path, MAX_CONTRACT)?;
        let plan: Contract = crate::wire::parse(text.as_bytes()).map_err(|_| {
            if let Ok(raw)=crate::wire::parse::<Value>(text.as_bytes())
                && let Some(cases)=raw["cases"].as_array()
                && let Some((i,c))=cases.iter().enumerate().find(|(_,c)| c.get("before").is_some() && c.get("after").is_none())
            {
                let name=c["name"].as_str().filter(|s|name_ok(s)).unwrap_or("unnamed");
                return Problem::blocked(format!("What should example {} ({name}) return after the fix? Supply its exact after value in the contract.",i+1));
            }
            Problem::blocked(
                "Invalid contract. Use a function or text contract with before and after values.",
            )
        })?;
        if matches!(plan, Contract::Suite { .. }) {
            return Err(Problem::blocked("Use --test for a selected suite."));
        }
        plan.validate(files)?;
        let identity = digest("bolt.contract-file/1", &[text.as_bytes()]);
        let id = hash_json("bolt.contract/1", &(&identity, checker_id(), &plan));
        Ok(Self {
            path: Some(path),
            identity,
            id,
            plan,
        })
    }
    pub fn group_digest(&self, revision: &str) -> Option<String> {
        let count = self.plan.members();
        if !(2..=4).contains(&count) {
            return None;
        }
        let py = self.plan.member(0)?.ends_with(".py");
        let mut requests = Vec::with_capacity(count);
        for i in 0..count {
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

    pub fn guest_digest(&self, index: usize, revision: &str) -> Option<String> {
        let task = self.plan.request(index)?;
        Some(hash_json(
            "bolt.guest/1",
            &(&task, revision, &self.id, guest::IMAGE),
        ))
    }
    pub fn current(&self, files: &Files) -> Result<()> {
        let actual = match (&self.path, &self.plan) {
            (Some(path), _) => Self::load(path, files),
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

    pub fn evidence(&self, rev: &str, body: ResponseBody) -> Result<Evidence> {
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
        let total = match &self.plan {
            Contract::Function { cases, .. } => cases.len(),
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
        if body.error.is_some() || body.line.is_some() || body.rows.len() != total {
            return Err(missing());
        }
        let mut failures = vec![];
        let mut example = None;
        for (i, row) in body.rows.iter().enumerate() {
            if row.id != i {
                return Err(missing());
            }
            let actual = match row.kind.as_str() {
                "return" => {
                    if row.value.get("$throws").is_some() {
                        return Err(missing());
                    }
                    row.value.clone()
                }
                "throw" if self.plan.vm() && row.value.as_str().is_some_and(identifier) => {
                    json!({"$throws":row.value})
                }
                _ => return Err(missing()),
            };
            let (name, inputs, before, after, unchanged) = match &self.plan {
                Contract::Function { cases, .. } => {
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
                Contract::Text { cases } => {
                    let c = &cases[i];
                    (
                        &c.name,
                        json!({"path":c.path,"literal":c.literal}),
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
            if first_bad || (example.is_none() && before != after) {
                example = Some(
                    json!({"name":name,"input":inputs,"before":before,"expected":after,"actual":actual,"arguments_unchanged":unchanged}),
                );
            }
        }
        Ok(Grade {
            revision: revision.into(),
            contract: self.id.clone(),
            check: self.plan.label().into(),
            baseline,
            total,
            observed_digest: hash_json("bolt.observations/1", body),
            passed: total - failures.len(),
            failures,
            skips: 0,
            example: example.ok_or_else(missing)?,
        })
    }
}

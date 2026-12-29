//! Derived evidence never grants access or sets a verdict. A lookup may
//! survive an unrelated private edit. A check always needs the entire
//! revision, immutable plan, checker and execution environment.
use crate::{
    contract::Contract,
    edit::Workspace,
    problem::{Status, digest, hash_json},
    store::Receipt,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::sync::Arc;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum Query {
    Span { start: usize, end: usize },
    Whole,
    Literal { selector: String, matches: u64 },
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Lookup {
    revision: String,
    /// None binds an absence or positive hit count to the entire selection.
    path: Option<String>,
    inputs: String,
    query: Query,
    evidence: String,
    stale: bool,
}

fn identity(workspace: &Workspace, path: &str) -> String {
    if path.is_empty() {
        return workspace.revision.clone();
    }
    let f = &workspace.files[path];
    let manifest = &workspace.scope.entries[path].manifest;
    if Arc::ptr_eq(f, &workspace.original[path]) {
        manifest.revision.into()
    } else {
        workspace.scope.entries[path].image(f).revision.into()
    }
}

impl Lookup {
    /// A scoped search and a whole-project search are different questions.
    /// Compare the current request with the recorded selector without
    /// preserving the original search text in a learned routine.
    pub(crate) fn fresh_literal(&self, revision: &str, query: &str) -> bool {
        !self.stale
            && self.revision == revision
            && self.inputs == revision
            && self.path.is_none()
            && matches!(&self.query, Query::Literal { selector, matches: 1 }
                if *selector == digest("bolt.query/1", &[query.as_bytes()]))
    }

    pub(crate) fn fresh_range(&self, revision: &str) -> Option<crate::edit::LineRange> {
        let Query::Span { start, end } = self.query else {
            return None;
        };
        if self.stale
            || self.revision != revision
            || start == 0
            || end < start
            || end - start >= 100
        {
            return None;
        }
        Some(crate::edit::LineRange {
            path: self.path.clone()?,
            start,
            end,
        })
    }
    fn new(ws: &Workspace, path: &str, query: Query) -> Self {
        let inputs = identity(ws, path);
        let evidence = hash_json("bolt.lookup/1", &(&inputs, &query));
        Self {
            revision: ws.revision.clone(),
            path: (!path.is_empty()).then(|| path.to_owned()),
            inputs,
            query,
            evidence,
            stale: false,
        }
    }
    pub fn span(ws: &Workspace, answer: &Value) -> Self {
        Self::new(
            ws,
            answer["path"].as_str().expect("validated inspection"),
            Query::Span {
                start: answer["start"].as_u64().unwrap() as usize,
                end: answer["end"].as_u64().unwrap() as usize,
            },
        )
    }
    pub fn whole(ws: &Workspace, path: &str) -> Self {
        Self::new(ws, path, Query::Whole)
    }
    pub fn literal(ws: &Workspace, path: &str, query: &str, result: &Value) -> Self {
        Self::new(
            ws,
            path,
            Query::Literal {
                selector: digest("bolt.query/1", &[query.as_bytes()]),
                matches: result["matches"].as_u64().unwrap(),
            },
        )
    }
    pub fn invalidate(&mut self, ws: &Workspace) {
        if !self.stale {
            self.stale = self.inputs != identity(ws, self.path.as_deref().unwrap_or(""));
        }
    }
    /// Reissue a span for current bytes. Never carry an editable old handle
    /// or an untracked tool result into a different revision.
    pub fn refresh(&self, ws: &mut Workspace, view: &mut Value) -> bool {
        if self.stale {
            return false;
        }
        let Some(path) = self.path.as_deref() else {
            return false;
        };
        let updated = match &self.query {
            Query::Span { start, end } => ws.inspect(path, *start, *end, "").ok(),
            Query::Literal { .. } if view["result"].get("citation").is_none() => {
                view["base"] = json!(ws.alias());
                return true;
            }
            _ => None,
        };
        if let Some(data) = updated {
            view["base"] = json!(ws.alias());
            view["result"] = data;
            return true;
        }
        false
    }
}

impl Receipt {
    pub fn remember(&mut self, lookup: Lookup) -> (usize, bool) {
        if let Some(i) = self
            .lookups
            .iter()
            .position(|q| !q.stale && q.evidence == lookup.evidence)
        {
            return (i, false);
        }
        let index = self.lookups.len();
        self.lookups.push(lookup);
        (index, true)
    }

    pub fn evidence_stale(&self) -> bool {
        self.problems
            .iter()
            .any(|p| matches!(p.status, Status::Stale | Status::Unresolved))
    }
    pub fn obligation_summary(&self) -> Value {
        let stale = self
            .lookups
            .iter()
            .filter(|q| q.stale || self.evidence_stale())
            .count();
        json!({"observations":self.lookups.len(),"stale":stale,
            "current":self.lookups.len()-stale,"scope":"selected files only",
            "required":self.frozen.as_ref().map(|f| f.plan.label()),
            "authority":"new authorization required on continuation",
            "details":"nymcode explain"})
    }
    /// Explanations are projections of the same validated receipt. Emit a
    /// row at a time, without copying source, prompts or search literals.
    pub fn obligations(
        &self,
        mut emit: impl FnMut(Value) -> crate::problem::Result<()>,
    ) -> crate::problem::Result<()> {
        let stale = self.evidence_stale();
        let state = |observed: &str| {
            if stale {
                "stale".to_owned()
            } else {
                observed.to_owned()
            }
        };
        emit(
            json!({"id":"intent","origin":"developer","criterion":self.intent,
            "scope":self.task,"inputs":[self.goal_digest],"verifier":"developer review",
            "state":"open","evidence_refs":[],"note":"Only the declared checks can be mechanically verified."}),
        )?;
        emit(
            json!({"id":"effects","origin":"policy","criterion":"no unresolved effects","scope":self.task,
            "inputs":[self.provider],"verifier":"durable effect ledger",
            "state":if self.outstanding(){"unavailable"}else{"supported"},
            "evidence_refs":self.unresolved_effects()}),
        )?;
        if self.explain_change {
            emit(
                json!({"id":"explanation","origin":"developer","criterion":"explanation citing the retained change",
                "scope":self.revision,"inputs":[self.goal_digest,self.revision],"verifier":"citation check and human review",
                "state":state(if self.trace.first_valid_candidate_us.is_none()||self.answer.is_empty()||self.refs.is_empty(){"open"}else{"supported"}),
                "evidence_refs":self.refs.iter().map(|v|&v["content"]).collect::<Vec<_>>()}),
            )?;
        }
        if self.intent == "ask" || self.chat_answer() {
            emit(
                json!({"id":"answer","origin":"request","criterion":"answer with inspected references",
                "scope":self.scope.revision,"inputs":[self.goal_digest,self.scope.revision],
                "verifier":"citation check only","state":state(if self.answer.is_empty()||self.refs.is_empty(){"unavailable"}else{"supported"}),
                "evidence_refs":self.refs.iter().map(|v|&v["content"]).collect::<Vec<_>>()}),
            )?;
        } else if let Some(f) = &self.frozen {
            for baseline in [true, false] {
                let grade = self.grade(baseline).ok();
                let phase = if baseline { "baseline" } else { "candidate" };
                let mut record = |i: usize,
                                  criterion: &str,
                                  preserve: Option<bool>,
                                  verifier: &str| {
                    let status = match &grade {
                        None => "unavailable",
                        Some(g)
                            if includes(
                                &g.not_run,
                                criterion,
                                preserve.is_none(),
                                i,
                                f.plan.members(),
                            ) =>
                        {
                            "unavailable"
                        }
                        Some(g)
                            if g.skips != 0
                                || includes(
                                    &g.failures,
                                    criterion,
                                    preserve.is_none(),
                                    i,
                                    f.plan.members(),
                                ) =>
                        {
                            "contradicted"
                        }
                        Some(_) => "supported",
                    };
                    let revision = if baseline {
                        Some(&self.scope.revision)
                    } else if self.patch.is_empty() {
                        None
                    } else {
                        Some(&self.revision)
                    };
                    emit(
                        json!({"id":format!("{phase}.{}",i+1),"origin":if !baseline && f.answered==Some(i+1) {"operator witness"} else if preserve.is_some(){"operator contract"}else{"frozen project suite"},
                        "criterion":criterion,"preserve":preserve,"scope":revision,"inputs":[f.id,self.checker,self.scope.revision],
                        "verifier":verifier,"state":state(status),
                        "evidence_refs":grade.iter().filter(|_| status != "unavailable").map(|g|&g.observed_digest).collect::<Vec<_>>() }),
                    )
                };
                match &f.plan {
                    Contract::Function {
                        cases, structure, ..
                    } => {
                        for (i, c) in cases.iter().enumerate() {
                            record(
                                i,
                                &c.name,
                                Some(c.before == c.after),
                                "host comparison of guest observations",
                            )?;
                        }
                        for (i, c) in structure.iter().enumerate() {
                            record(
                                i + cases.len(),
                                &c.name,
                                Some(c.before == c.after),
                                c.verifier(),
                            )?;
                        }
                    }
                    Contract::Text { cases } => {
                        for (i, c) in cases.iter().enumerate() {
                            record(i, &c.name, Some(c.before == c.after), c.verifier())?;
                        }
                    }
                    Contract::Suite { entry, regressions } => {
                        for (i, path) in std::iter::once(entry).chain(regressions).enumerate() {
                            record(i, path, None, f.plan.label())?;
                        }
                    }
                }
            }
        } else {
            emit(
                json!({"id":"acceptance","origin":"request","criterion":"independent check",
                "scope":self.revision,"inputs":[],"verifier":null,"state":"unavailable","evidence_refs":[]}),
            )?;
        }
        for (i, fact) in self.lookups.iter().enumerate() {
            let criterion = match fact.query {
                Query::Literal { matches: 0, .. } => "literal absent",
                Query::Literal { .. } => "literal count",
                Query::Span { .. } => "source span",
                Query::Whole => "whole file",
            };
            emit(
                json!({"id":format!("lookup.{}",i+1),"origin":"inspect","criterion":criterion,
                "scope":fact.path.as_deref().unwrap_or("entire selection"),"inputs":[fact.inputs],
                "observed_on":fact.revision,"verifier":"exact source","state":state(if fact.stale{"stale"}else{"supported"}),
                "evidence_refs":[fact.evidence]}),
            )?;
        }
        Ok(())
    }
}

fn includes(names: &[String], name: &str, suite: bool, index: usize, members: usize) -> bool {
    names.iter().any(|n| {
        if suite {
            members <= 1 || n.starts_with(&format!("[{}] ", index + 1))
        } else {
            n == name
        }
    })
}

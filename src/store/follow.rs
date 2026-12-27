//! Follow an investigation by re-reading its cited intervals under a new
//! grant. Reuse locations only. Answers and absence claims have other inputs.
use super::{Receipt, Store, damaged};
use crate::{
    edit::Workspace,
    problem::{Problem, Result, Status, digest, valid_hex},
    runtime::Clock,
    source::{Files, Original, Scope},
};
use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Follow {
    pub task: String,
    pub revision: String,
    pub ranges: Vec<Range>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Range {
    pub path: String,
    pub start: usize,
    pub end: usize,
    from: usize,
    to: usize,
    content: String,
}

impl Range {
    fn resolve(&self, files: &Files) -> Option<usize> {
        let file = files.get(&self.path)?;
        let prefix = file.get(..self.from)?;
        let body = file.get(self.from..self.to)?;
        if (!prefix.is_empty() && !prefix.ends_with('\n'))
            || (self.to != file.len() && !body.ends_with('\n'))
            || (body.is_empty() && !file.is_empty())
            || self.start != memchr::memchr_iter(b'\n', prefix.as_bytes()).count() + 1
            || self.content != digest("bolt.span/1", &[body.as_bytes()])
        {
            return None;
        }
        Some(self.start + body.split_inclusive('\n').count().max(1) - 1)
    }

    pub fn inspect(&self, workspace: &mut Workspace) -> Result<Value> {
        let value = workspace.inspect(&self.path, self.start, self.end, "")?;
        let handle = value["span"].as_str().ok_or_else(damaged)?;
        let issued = workspace.reference(handle)?;
        if issued["from"] != self.from
            || issued["to"] != self.to
            || issued["content"] != self.content
            || issued["path"] != self.path
            || issued["revision"] != workspace.revision
        {
            return Err(damaged());
        }
        Ok(value)
    }
}

impl Follow {
    fn bound(&self) -> Result<()> {
        let mut remaining = 12 * 1024usize;
        for range in &self.ranges {
            if self.ranges.len() > 4
                || range.end < range.start
                || range.end - range.start >= 200
                || range.to < range.from
                || range.to - range.from > remaining
            {
                return Err(Problem::exhausted(
                    "Citations exceed four excerpts, 200 lines each or 12 KiB total. Start a fresh task with --focus.",
                ));
            }
            remaining -= range.to - range.from;
        }
        Ok(())
    }

    // After the new receipt is sealed, its evidence depends only on its
    // own approved base. Expiring the older journal cannot change its grade.
    pub(super) fn validate(&self, base: &Files) -> Result<()> {
        if !valid_hex(&self.task, 32)
            || !valid_hex(&self.revision, 64)
            || self.ranges.is_empty()
            || self.bound().is_err()
            || self
                .ranges
                .iter()
                .enumerate()
                .any(|(i, r)| self.ranges[..i].contains(r) || r.resolve(base) != Some(r.end))
        {
            return Err(damaged());
        }
        Ok(())
    }
}

impl Receipt {
    // A chat can authorize private edits. Only an untouched answer may
    // supply citations for a follow-up. The next request grants its own access.
    pub(crate) fn chat_answer(&self) -> bool {
        self.intent == "chat"
            && self.status == Status::Answered
            && self.revision == self.scope.revision
            && self.patch.is_empty()
            && self.usage.edits == 0
            && self.usage.checks == 0
            && self.usage.guest_attempts == 0
            && self.before.is_none()
            && self.after.is_none()
            && self.restored.is_none()
    }
}

impl Store {
    pub fn follow(
        &self,
        task: &str,
        scope: &Scope,
        base: &Original,
        clock: &Clock,
    ) -> Result<Follow> {
        let previous = self.read(task)?;
        previous.basis()?;
        if previous.status != Status::Answered
            || (previous.intent != "ask" && !previous.chat_answer())
            || previous.answer.is_empty()
            || !previous.patch.is_empty()
            || !previous.problems.is_empty()
            || previous.frozen.is_some()
            || previous.refs.is_empty()
            || previous.revision != previous.scope.revision
            || previous.limits.policy_id != clock.limits.policy_id
        {
            return Err(Problem::blocked(
                "Follow requires an answered read-only task under the same policy.",
            ));
        }
        let mut result = Follow {
            task: task.into(),
            revision: previous.revision,
            ranges: vec![],
        };
        // Do not call previous.current(). Its scope may include files the
        // caller has not selected for this turn. Only access the new seal.
        for reference in &previous.refs {
            clock.guard()?;
            let path = reference["path"].as_str().ok_or_else(damaged)?;
            if !scope.entries.contains_key(path) {
                return Err(Problem::blocked(
                    "Approve every cited file for this task before following an answer.",
                ));
            }
            if !scope.same_input(&previous.scope, path) {
                return Err(Problem::stale(
                    "A cited file or its project changed. Investigate the new source first.",
                ));
            }
            if reference["revision"] != result.revision {
                return Err(damaged());
            }
            let number = |key: &str| {
                reference[key]
                    .as_u64()
                    .and_then(|n| usize::try_from(n).ok())
                    .ok_or_else(damaged)
            };
            let mut range = Range {
                path: path.into(),
                start: number("line")?,
                end: 0,
                from: number("from")?,
                to: number("to")?,
                content: reference["content"].as_str().ok_or_else(damaged)?.into(),
            };
            range.end = range.resolve(base).ok_or_else(damaged)?;
            if !result.ranges.contains(&range) {
                result.ranges.push(range);
                result.bound()?;
            }
        }
        Ok(result)
    }
}

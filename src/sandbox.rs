//! Session authority to inspect across folders without host execution.
//! Keep the project anchor fixed. Each file has its own immutable disk seal.
//! Edits operate only on memory, and programs only see copied virtual paths.
pub(crate) mod runner;

use crate::{
    edit::{Edit, Workspace},
    problem::{Problem, Result, hash_json, valid_hex},
    runtime::Clock,
    source::{self, Files, Manifest, across},
    store::trust::Access,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::{Path, PathBuf},
    sync::Arc,
};

pub(crate) fn allowed(clock: &Clock) -> Result<()> {
    clock.guard()?;
    if clock.limits.policy_id.is_some() || clock.limits.bare || clock.limits.no_history {
        return Err(Problem::blocked(
            "Sandboxed access is unavailable with managed policy, bare operation or disabled history.",
        ));
    }
    Ok(())
}

// Budget both immutable and edited bytes. Charge small entries separately so
// that many empty files cannot evade the bound.
const COPY_BUDGET: usize = 8 * 1024 * 1024;
const HANDLES: usize = 256;
const MAPPING_LIMIT: usize = 128 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Change {
    pub(crate) path: PathBuf,
    pub(crate) name: String,
    // Includes the root and file identities in addition to the preimage.
    pub(crate) seal: String,
    pub(crate) patch_bytes: usize,
    pub(crate) before: Manifest,
    pub(crate) after: Manifest,
}

/// No grant and no executable content is recoverable from this record.
/// The patch is relative to private names. Never interpret names in a
/// previous receipt as permission to open a current host path.
#[derive(Debug, Default, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Report {
    pub(crate) changes: Vec<Change>,
    pub(crate) patch: String,
    pub(crate) edits: u32,
    pub(crate) runs: Vec<(String, String)>,
}

impl Report {
    pub(crate) fn digest(&self) -> String {
        hash_json("bolt.sandbox.private/1", self)
    }

    pub(crate) fn valid(&self) -> bool {
        if self.patch.len() > source::PATCH_CAP
            || (self.edits == 0) != self.patch.is_empty()
            || self.patch.is_empty() != self.changes.is_empty()
            || self.changes.len() > MAPPING_LIMIT / 256
            || self
                .runs
                .iter()
                .any(|(id, request)| !valid_hex(id, 32) || !valid_hex(request, 64))
            || !serde_json::to_vec(&self.changes).is_ok_and(|v| v.len() <= MAPPING_LIMIT)
            || source::safe_text(&self.patch).is_err()
        {
            return false;
        }
        let mut paths = BTreeSet::new();
        let mut names = BTreeSet::new();
        let mut patch = self.patch.as_str();
        for file in &self.changes {
            if !file.path.is_absolute()
                || !valid_hex(&file.seal, 64)
                || !paths.insert(&file.path)
                || !names.insert(file.name.to_ascii_lowercase())
                || !file.path.to_str().is_some_and(|p| {
                    source::safe_text(p).is_ok() && !p.chars().any(char::is_control)
                })
                || file.before.path != file.name
                || file.after.path != file.name
                || file.before.mode != file.after.mode
                || file.before.bytes > source::FILE_CAP
                || file.after.bytes > source::FILE_CAP
                || !file.before.present
                || !file.after.present
                || file.before.content == file.after.content
                || source::valid_path(&file.name).is_err()
                || file.path.file_name() != Path::new(&file.name).file_name()
            {
                return false;
            }
            let Some((part, tail)) = patch.split_at_checked(file.patch_bytes) else {
                return false;
            };
            if !part
                .strip_prefix(&header(&file.name))
                .is_some_and(|s| s.starts_with("@@ ") && s.ends_with('\n'))
            {
                return false;
            }
            patch = tail;
        }
        patch.is_empty()
    }

    /// Only a new explicit terminal action under a current sandbox grant may
    /// reopen changed inputs. Replay by itself never opens these host paths.
    pub(crate) fn check_export(&self, access: &Access, clock: &Clock) -> Result<()> {
        check(access, clock)?;
        if !self.valid() || self.changes.is_empty() {
            return Err(Problem::blocked(
                "No complete private sandbox patch to export.",
            ));
        }
        let mut patch = self.patch.as_str();
        for file in &self.changes {
            clock.guard()?;
            let (part, tail) = patch.split_at(file.patch_bytes);
            patch = tail;
            let (scope, original) = across::open(&file.path, access.private_state(), true)?;
            if hash_json("bolt.sandbox.copy/1", &scope) != file.seal {
                return Err(Problem::stale(
                    "A source changed after the sandbox task. No export.",
                ));
            }
            let (leaf, entry) = scope.entries.first_key_value().ok_or_else(stale)?;
            let before = Manifest::new(&file.name, entry.manifest.mode, &original[leaf]);
            let body = part.strip_prefix(&header(&file.name)).ok_or_else(stale)?;
            let local = header(leaf) + body;
            let result = crate::edit::apply(&scope, &original, &local)?;
            let after = Manifest::new(&file.name, entry.manifest.mode, &result[leaf]);
            if file.before != before
                || file.after != after
                || crate::edit::diff(&scope, &original, &result)? != local
            {
                return Err(Problem::recovery(
                    "The stored private diff does not match its manifests.",
                ));
            }
        }
        check(access, clock)
    }
}

fn header(name: &str) -> String {
    format!("--- a/{name}\n+++ b/{name}\n")
}

struct Copy {
    // local is always a single verified leaf, even for a nested virtual name.
    local: String,
    name: String,
    work: Workspace,
}

impl Copy {
    fn size(&self) -> usize {
        2048 + self.local.len()
            + self.name.len()
            + self.work.original[&self.local].len()
            + self.work.files[&self.local].len()
    }

    fn record(&self, path: &Path, report: &mut Report) -> Result<()> {
        if self.work.patch.is_empty() {
            return Ok(());
        }
        let body = self
            .work
            .patch
            .strip_prefix(&header(&self.local))
            .ok_or_else(|| Problem::recovery("Unexpected private patch headers."))?;
        let first = header(&self.name);
        if report.patch.len() + first.len() + body.len() > source::PATCH_CAP {
            return Err(Problem::exhausted(
                "Private diff exceeds the patch allowance.",
            ));
        }
        report.patch.push_str(&first);
        report.patch.push_str(body);
        let manifest = &self.work.scope.entries[&self.local].manifest;
        let create = |text| Manifest::new(&self.name, manifest.mode, text);
        report.changes.push(Change {
            name: self.name.clone(),
            seal: hash_json("bolt.sandbox.copy/1", &self.work.scope),
            patch_bytes: first.len() + body.len(),
            path: path.to_owned(),
            before: create(&self.work.original[&self.local]),
            after: create(&self.work.files[&self.local]),
        });
        Ok(())
    }
}

#[derive(Default)]
pub(crate) struct Private {
    copies: BTreeMap<PathBuf, Copy>,
    // Global handles never cross tasks or an edit. The inner workspace
    // independently checks revision, byte bounds, old bytes and permission.
    handles: BTreeMap<String, (PathBuf, String)>,
    next: usize,
    generation: u32,
    folders: Vec<PathBuf>,
}

fn check(access: &Access, clock: &Clock) -> Result<()> {
    allowed(clock)?;
    if access.permissions != b's' || !access.trusted() {
        return Err(Problem::blocked("Select Sandboxed access for this chat."));
    }
    access.current(clock)
}

pub(crate) fn preview(access: &Access, name: &str, clock: &Clock) -> Result<Value> {
    Private::default().inspect(access, clock, false, name, 1, 0, "")
}

impl Private {
    pub(crate) fn base(&self) -> String {
        format!("r{}", self.generation)
    }

    pub(crate) fn guard(&self, access: &Access, clock: &Clock) -> Result<()> {
        check(access, clock)?;
        // Neither file timestamps nor a cached lookup prove freshness.
        for (path, copy) in &self.copies {
            clock.guard()?;
            let writable = copy.work.scope.entries[&copy.local].writable;
            let (fresh, original) = across::open(path, access.private_state(), writable)?;
            if fresh != *copy.work.scope || *original != *copy.work.original {
                return Err(Problem::stale(
                    "A sandbox input changed. No files were saved.",
                ));
            }
        }
        // Recheck the grant and project after the potentially long walk.
        check(access, clock)
    }

    fn virtual_path(&mut self, project: &Path, path: &Path) -> Result<String> {
        let alias = if let Ok(rel) = path.strip_prefix(project) {
            format!("project/{}", rel.to_string_lossy().replace('\\', "/"))
        } else {
            let parent = path
                .parent()
                .ok_or_else(|| Problem::blocked("Expected a file."))?;
            let index = if let Some(i) = self.folders.iter().position(|p| p == parent) {
                i
            } else {
                self.folders.push(parent.to_owned());
                self.folders.len() - 1
            };
            let leaf = path
                .file_name()
                .and_then(|s| s.to_str())
                .ok_or_else(|| Problem::blocked("Use a visible source file."))?;
            format!("folder{}/{leaf}", index + 1)
        };
        source::valid_path(&alias)?;
        if self.copies.iter().any(|(key, f)| {
            key.to_string_lossy()
                .eq_ignore_ascii_case(&path.to_string_lossy())
                || f.name.eq_ignore_ascii_case(&alias)
        }) {
            return Err(Problem::blocked("Ambiguous sandbox file name."));
        }
        Ok(alias)
    }

    pub(crate) fn files(&self) -> Files {
        self.copies
            .values()
            .map(|f| (f.name.clone(), f.work.files[&f.local].clone()))
            .collect()
    }

    pub(crate) fn catalog(&self) -> Value {
        let mut files = Vec::new();
        let mut bytes = 0;
        for (path, file) in &self.copies {
            let row = json!({"path":path, "copy":file.name, "editable":file.work.scope.entries[&file.local].editable()});
            bytes += serde_json::to_vec(&row).unwrap().len();
            if bytes > 4096 {
                break;
            }
            files.push(row);
        }
        json!({"omitted":self.copies.len()-files.len(),"files":files})
    }

    #[allow(clippy::too_many_arguments)]
    pub(crate) fn inspect(
        &mut self,
        access: &Access,
        clock: &Clock,
        write: bool,
        name: &str,
        start: usize,
        end: usize,
        query: &str,
    ) -> Result<Value> {
        check(access, clock)?;
        // Inspection always takes real paths. A relative path may have
        // the same spelling as a guest alias and must keep its meaning.
        let path = across::resolve(&access.project, access.private_state(), name)?;
        if !self.copies.contains_key(&path) {
            if let Some(listing) = across::list(&path, access.private_state(), start, end, query)? {
                return Ok(listing);
            }
            let (scope, original) = across::open(&path, access.private_state(), write)?;
            let local = scope
                .entries
                .first_key_value()
                .filter(|_| scope.entries.len() == 1)
                .map(|(p, _)| p.clone())
                .ok_or_else(|| Problem::blocked("Expected a single source."))?;
            let bytes: usize = self
                .copies
                .iter()
                .map(|(k, f)| k.as_os_str().len() + f.size())
                .sum();
            if bytes + 4096 + 2 * original[&local].len() + path.as_os_str().len() > COPY_BUDGET {
                return Err(Problem::exhausted(
                    "Sandbox copy budget reached. Start a smaller request.",
                ));
            }
            let alias = self.virtual_path(&access.project, &path)?;
            self.copies.insert(
                path.clone(),
                Copy {
                    local,
                    name: alias,
                    work: Workspace::new(Arc::new(scope), original),
                },
            );
        }
        let file = self.copies.get_mut(&path).unwrap();
        let mut result = file.work.inspect(&file.local, start, end, query)?;
        if let Some(inner) = result["span"].as_str() {
            let pair = (path.clone(), inner.to_owned());
            let id = if let Some((id, _)) = self.handles.iter().find(|(_, v)| **v == pair) {
                id.clone()
            } else {
                if self.handles.len() >= HANDLES {
                    return Err(Problem::exhausted("Too many active sandbox spans."));
                }
                self.next += 1;
                let id = format!("s{}", self.next);
                self.handles.insert(id.clone(), pair);
                id
            };
            result["span"] = json!(id);
        }
        result["path"] = json!(path);
        result["copy"] = json!(file.name);
        result["base"] = json!(self.base());
        Ok(result)
    }

    pub(crate) fn cite(&self, refs: &[String]) -> Result<Vec<Value>> {
        refs.iter()
            .map(|id| {
                let (path, handle) = self.handles.get(id).ok_or_else(stale)?;
                let mut item = self.copies[path].work.reference(handle)?;
                item["path"] = json!(path);
                item["sandboxed"] = json!(true);
                Ok(item)
            })
            .collect()
    }

    pub(crate) fn change(
        &mut self,
        access: &Access,
        clock: &Clock,
        base: &str,
        edits: &[Edit],
        report: &mut Report,
    ) -> Result<Value> {
        check(access, clock)?;
        if base != self.base() {
            return Err(stale());
        }
        if !(1..=16).contains(&edits.len()) {
            return Err(Problem::blocked("Submit 1–16 private replacements."));
        }
        let mut groups = BTreeMap::<PathBuf, Vec<Edit>>::new();
        for edit in edits {
            let Edit::Exact { span, old, new } = edit else {
                return Err(Problem::partial(
                    "Use an exact old and new substring in the inspected span.",
                ));
            };
            let (path, handle) = self.handles.get(span).ok_or_else(stale)?;
            groups.entry(path.clone()).or_default().push(Edit::Exact {
                span: handle.clone(),
                old: old.clone(),
                new: new.clone(),
            });
        }
        let mut staged = BTreeMap::new();
        for (path, items) in groups {
            clock.guard()?;
            let file = &self.copies[&path];
            let mut work = file.work.clone();
            work.change(&work.alias(), &items)?;
            staged.insert(
                path,
                Copy {
                    work,
                    name: file.name.clone(),
                    local: file.local.clone(),
                },
            );
        }
        let mut next = Report {
            edits: self.generation + 1,
            runs: report.runs.clone(),
            ..Report::default()
        };
        let mut total = 0;
        for (path, original) in &self.copies {
            let file = staged.get(path).unwrap_or(original);
            total += file.size() + path.as_os_str().len();
            if total > COPY_BUDGET {
                return Err(Problem::exhausted("Sandbox private workspace is full."));
            }
            file.record(path, &mut next)?;
        }
        if !next.valid() {
            return Err(Problem::blocked(
                "Private patch or path map exceeds the sandbox limits.",
            ));
        }
        self.guard(access, clock)?;
        // No partially installed multi-file batch, even on a late conflict.
        let changed: Vec<_> = staged.values().map(|f| f.name.clone()).collect();
        self.copies.extend(staged);
        self.handles.clear();
        for f in self.copies.values_mut() {
            f.work.discard_spans();
        }
        self.generation += 1;
        *report = next;
        Ok(
            json!({"base":self.base(), "sandboxed":true, "changed":changed,
            "patch_bytes":report.patch.len(),"note":"Private only. Old spans expired. Inspect any other inputs before a guest run. Finish when done."}),
        )
    }
}

fn stale() -> Problem {
    Problem::stale("Unknown or stale sandbox span. Inspect the current copy again.")
}

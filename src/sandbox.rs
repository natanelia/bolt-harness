//! Session authority to inspect across folders without host execution.
//! Keep the project anchor fixed. Each file has its own immutable disk seal.
//! Edits operate only on memory, and programs only see copied virtual paths.
mod layout;
pub(crate) mod runner;

use crate::problem::Status;
use crate::store::{Receipt, Store};
use crate::{
    edit::{Edit, Workspace},
    problem::{Problem, Result, hash_json, valid_hex},
    runtime::Clock,
    source::{self, Files, Manifest, across, scan::folder},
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

/// A parked draft owns two short identifiers only. There is no entry
/// point to construct one from a command, tool result or an old journal.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Draft {
    pub(crate) task: String,
    digest: String,
}

impl Draft {
    pub(crate) fn finished(task: &Receipt) -> Option<Self> {
        let report = task.sandbox.as_deref()?;
        if task.status != Status::Partial
            || task.outstanding()
            || task.host != Some(false)
            || task.answer.is_empty()
            || report.patch.is_empty()
            || task
                .trace
                .spans
                .iter()
                .rev()
                .find(|s| s.operation == "sandbox_edit")
                .is_none_or(|s| s.outcome != "complete")
        {
            return None;
        }
        Some(Self {
            task: task.task.clone(),
            digest: report.digest(),
        })
    }

    pub(crate) fn restore(&self, access: &Access, store: &Store, clock: &Clock) -> Result<Private> {
        check(access, clock)?;
        let previous = store.read(&self.task)?;
        access.check_task(&previous, clock)?;
        previous.current()?;
        if Draft::finished(&previous).as_ref() != Some(self) {
            return Err(Problem::stale("The active sandbox draft has changed."));
        }
        let mut work = Private::default();
        let mut size = 0usize;
        previous
            .sandbox
            .as_ref()
            .unwrap()
            .visit(access, clock, |path, file| {
                size += path.as_os_str().len() + file.size();
                if size > COPY_BUDGET {
                    return Err(Problem::exhausted(
                        "The private draft exceeds its copy budget.",
                    ));
                }
                work.restore_name(&access.project, path, &file.name)?;
                work.copies.insert(path.to_owned(), file);
                Ok(())
            })?;
        work.guard(access, clock)?;
        Ok(work)
    }
}

/// No grant and no executable authority is recoverable from this record.
/// The patch is relative to private names. Never interpret names in a
/// previous receipt as permission to open a current host path.
#[derive(Debug, Default, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Report {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) prior: Option<Draft>,
    pub(crate) changes: Vec<Change>,
    pub(crate) patch: String,
    pub(crate) edits: u32,
    pub(crate) runs: Vec<(String, String)>,
}

impl Report {
    pub(crate) fn draft_revision(&self) -> Option<String> {
        if self.patch.is_empty() {
            self.prior.as_ref().map(|d| d.digest.clone())
        } else {
            Some(self.digest())
        }
    }

    pub(crate) fn digest(&self) -> String {
        hash_json("bolt.sandbox.private/1", self)
    }

    pub(crate) fn valid(&self) -> bool {
        if self
            .prior
            .as_ref()
            .is_some_and(|d| !valid_hex(&d.task, 32) || !valid_hex(&d.digest, 64))
            || self.patch.len() > source::PATCH_CAP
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
        self.visit(access, clock, |_, _| Ok(()))
    }

    fn visit(
        &self,
        access: &Access,
        clock: &Clock,
        mut receive: impl FnMut(&Path, Copy) -> Result<()>,
    ) -> Result<()> {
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
            let leaf = leaf.to_owned();
            let mode = entry.manifest.mode;
            let mut work = Workspace::new(Arc::new(scope), original);
            work.import(&local)?;
            let after = Manifest::new(&file.name, mode, &work.files[&leaf]);
            if file.before != before || file.after != after || work.patch != local {
                return Err(Problem::recovery(
                    "The stored private diff does not match its manifests.",
                ));
            }
            receive(
                &file.path,
                Copy {
                    local: leaf,
                    work,
                    name: file.name.clone(),
                    opened: false,
                },
            )?;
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
    opened: bool,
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
    folders: BTreeMap<PathBuf, usize>,
    searches: Vec<folder::Proof>,
}

pub(crate) fn check(access: &Access, clock: &Clock) -> Result<()> {
    allowed(clock)?;
    if access.permissions != b's' || !access.trusted() {
        return Err(Problem::blocked("Select Sandboxed access for this chat."));
    }
    access.current(clock)
}

pub(crate) fn preview(
    access: &Access,
    range: &crate::edit::LineRange,
    clock: &Clock,
) -> Result<Value> {
    let view = Private::default().inspect(access, clock, false, range, "", false)?;
    // Do not display a prefix as the requested excerpt, or interpret the
    // line numbers as a slice of a list of names.
    if range.end != 0
        && (view["span"].as_str().is_none()
            || view["start"] != range.start
            || view["end"] != range.end)
    {
        return Err(Problem::blocked(
            "Choose existing file lines within 12 KiB. Nothing was sent.",
        ));
    }
    Ok(view)
}

impl Private {
    pub(crate) fn base(&self) -> String {
        format!("r{}", self.generation)
    }

    pub(crate) fn guard(&self, access: &Access, clock: &Clock) -> Result<()> {
        check(access, clock)?;
        // A negative search also depends on files that were never opened.
        for proof in &self.searches {
            proof.check(access, clock)?;
        }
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

    // The order of first inspection may differ from receipt order. Bind
    // every restored folder to its original number, including sparse IDs.
    fn restore_name(&mut self, project: &Path, path: &Path, name: &str) -> Result<()> {
        if !path.starts_with(project) {
            let parent = path.parent().ok_or_else(stale)?;
            let index = name
                .split_once('/')
                .and_then(|(alias, _)| alias.strip_prefix("folder"))
                .and_then(|n| n.parse::<usize>().ok())
                .filter(|n| (1..=COPY_BUDGET / 1024).contains(n))
                .ok_or_else(stale)?;
            if self
                .folders
                .iter()
                .any(|(p, i)| (*i == index) != (p == parent))
            {
                return Err(stale());
            }
            self.folders.insert(parent.to_owned(), index);
        }
        if self.virtual_path(project, path)? != name {
            return Err(Problem::stale("The private folder mapping changed."));
        }
        Ok(())
    }

    fn virtual_path(&mut self, project: &Path, path: &Path) -> Result<String> {
        let alias = if let Ok(rel) = path.strip_prefix(project) {
            format!("project/{}", rel.to_string_lossy().replace('\\', "/"))
        } else {
            let parent = path
                .parent()
                .ok_or_else(|| Problem::blocked("Expected a file."))?;
            let index = if let Some(&i) = self.folders.get(parent) {
                i
            } else {
                let mut i = self.folders.len() + 1;
                if self.folders.values().any(|&n| n == i) {
                    let used = self.folders.values().copied().collect::<BTreeSet<_>>();
                    i = (1..=i).find(|n| !used.contains(n)).ok_or_else(stale)?;
                }
                self.folders.insert(parent.to_owned(), i);
                i
            };
            let leaf = path
                .file_name()
                .and_then(|s| s.to_str())
                .ok_or_else(|| Problem::blocked("Use a visible source file."))?;
            format!("folder{index}/{leaf}")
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

    pub(crate) fn catalog(&self, write: bool) -> Value {
        let mut files = Vec::new();
        let mut bytes = 0;
        for (path, file) in &self.copies {
            let row = json!({"path":path, "copy":file.name, "editable":write && file.work.scope.entries[&file.local].editable(),
            "private":!file.work.patch.is_empty(),"opened":file.opened});
            bytes += serde_json::to_vec(&row).unwrap().len();
            if bytes > 4096 {
                break;
            }
            files.push(row);
        }
        json!({"omitted":self.copies.len()-files.len(),"files":files})
    }

    fn search(&mut self, access: &Access, clock: &Clock, name: &str, query: &str) -> Result<Value> {
        let mut drafts = folder::Drafts::default();
        for (path, file) in &self.copies {
            if !file.work.patch.is_empty() {
                drafts.add(
                    &file.work.scope.entries[&file.local],
                    path,
                    &file.work.files[&file.local],
                )?;
            }
        }
        let (proof, findings) = folder::find(
            access,
            clock,
            name,
            &[query.to_owned()],
            folder::View::Agent(&drafts),
            &self.searches,
        )?;
        if let Some(prior) = self.searches.iter().find(|p| p.path == proof.path) {
            if *prior != proof {
                return Err(Problem::stale("The searched folder changed."));
            }
        } else {
            let cost = |p: &folder::Proof| p.path.as_os_str().len() + size_of::<folder::Proof>();
            if self.searches.iter().map(cost).sum::<usize>() + cost(&proof) > MAPPING_LIMIT {
                return Err(Problem::exhausted(
                    "Search references exceed the private path allowance.",
                ));
            }
            self.searches.push(proof);
        }
        let mut answer = findings.value(name);
        answer["base"] = json!(self.base());
        answer["next"] = json!(
            "Inspect the chosen file by its original path for a citation, edit or guest run."
        );
        Ok(answer)
    }

    pub(crate) fn inspect(
        &mut self,
        access: &Access,
        clock: &Clock,
        write: bool,
        range: &crate::edit::LineRange,
        query: &str,
        include_line: bool,
    ) -> Result<Value> {
        check(access, clock)?;
        let (name, start, end) = (&range.path, range.start, range.end);
        if let Some(folder) = name.strip_suffix("/**") {
            if query.is_empty() || start > 1 || end != 0 {
                return Err(Problem::partial(
                    "Use folder/** with a literal query and no line range.",
                ));
            }
            return self.search(access, clock, folder, query);
        }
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
                    opened: false,
                    work: Workspace::new(Arc::new(scope), original),
                },
            );
        }
        let base = self.base();
        let file = self.copies.get_mut(&path).unwrap();
        let mut result = if include_line {
            file.work.search(&file.local, query, true)?
        } else {
            file.work.inspect(&file.local, start, end, query)?
        };
        // Each inner workspace has its own s1 and revision counter. Bind
        // citations just like direct reads, even if a different file changed.
        let view = if result.get("citation").is_some() {
            let citation = &mut result["citation"];
            citation["path"] = json!(path);
            citation["base"] = json!(base);
            if !write {
                citation["editable"] = json!(false);
            }
            citation
        } else {
            &mut result
        };
        if let Some(inner) = view["span"].as_str() {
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
            view["span"] = json!(id);
        }
        file.opened = true;
        if !write {
            result["editable"] = json!(false);
            if result.get("edit").is_some() {
                result["edit"] = json!("read only");
            }
        }
        result["path"] = json!(path);
        result["copy"] = json!(file.name);
        result["base"] = json!(base);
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
                    opened: true,
                    local: file.local.clone(),
                },
            );
        }
        let mut next = Report {
            prior: report.prior.clone(),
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

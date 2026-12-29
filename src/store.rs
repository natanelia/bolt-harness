//! Integrity-framed journals. Persist an effect before dispatch. Never replay it.
pub(crate) mod display;
pub mod follow;
mod frames;
use frames::Frames;
mod history;
mod impact;
mod launcher;
pub use impact::{Apply, Impact};
pub use launcher::LauncherLease;
pub mod learn;
pub mod meter;
mod order;
mod pool;
mod publication;
pub(crate) use publication::review_sandbox;
pub use publication::{Package, VerifyExport, export, review_export};
mod recent;
mod recovery;
mod regrade;
pub use recovery::Reconcile;
pub mod retention;
mod review;
pub(crate) use review::{Judgment, Timing};
pub mod session;
mod tokens;
pub(crate) mod trust;
pub use tokens::{Tokens, WriteLifetimes};
mod watermark;
use crate::{
    contract::{self, Contract, Evidence, Frozen, Grade},
    edit,
    problem::{Problem, Result, Status, hash_json, valid_hex},
    runtime::{Clock, Limits, Trace, wall_ms},
    source::{Files, Original, Scope, component_ok, excludes, read_checked, root},
};
use cap_fs_ext::{DirExt, FollowSymlinks, OpenOptionsFollowExt};
use cap_std::fs::{Dir, DirBuilder, File, OpenOptions};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    env,
    io::Write,
    path::{Component, Path, PathBuf},
};

const LIMIT: usize = 4 * 1024 * 1024;
const FRAME_LIMIT: usize = 768 * 1024;
const DELIVERY_RESERVE: usize = FRAME_LIMIT + 64 * 1024;
const HEADER: usize = 4 + 4 + 4 + 32;
const MAGIC: &[u8; 4] = b"BH3\0";

pub fn id() -> Result<String> {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes)
        .map_err(|_| Problem::blocked("No secure task identifier available."))?;
    Ok(hex::encode(bytes))
}

pub fn default_root() -> Result<PathBuf> {
    let variable = |name| {
        env::var_os(name)
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
    };
    let location = if cfg!(target_os = "windows") {
        variable("LOCALAPPDATA")
    } else if cfg!(target_os = "macos") {
        variable("HOME").map(|h| h.join("Library/Application Support"))
    } else {
        variable("XDG_STATE_HOME").or_else(|| variable("HOME").map(|h| h.join(".local/state")))
    };
    Ok(location
        .ok_or_else(|| Problem::blocked("Specify --state outside the project."))?
        .join("nymcode"))
}

pub(crate) fn sync_dir(dir: &Dir) -> Result<()> {
    #[cfg(unix)]
    {
        // cap-std may use an O_PATH descriptor. Reopen '.' for directory sync.
        dir.open(".")
            .and_then(|f| f.sync_all())
            .map_err(|e| Problem::io("Cannot sync the private directory", e))?;
    }
    #[cfg(not(unix))]
    let _ = dir;
    Ok(())
}
fn private(dir: &Dir) -> Result<()> {
    #[cfg(unix)]
    {
        use cap_std::fs::MetadataExt;
        let m = dir
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot inspect private storage", e))?;
        // SAFETY: geteuid has no preconditions.
        if m.uid() != unsafe { libc::geteuid() } || m.mode() & 0o077 != 0 {
            return Err(Problem::blocked(
                "Private state must be owned by you and inaccessible to other users (mode 0700).",
            ));
        }
    }
    #[cfg(not(unix))]
    let _ = dir;
    Ok(())
}

fn create_directory(dir: &Dir, name: &str) -> Result<Dir> {
    if !component_ok(name) {
        return Err(Problem::blocked("Unsupported destination name."));
    }
    let mut builder = DirBuilder::new();
    #[cfg(unix)]
    cap_std::fs::DirBuilderExt::mode(&mut builder, 0o700);
    #[cfg(not(unix))]
    let _ = &mut builder;
    dir.create_dir_with(name, &builder)
        .map_err(|e| Problem::io("Cannot create a fresh private directory", e))?;
    let new = dir
        .open_dir_nofollow(name)
        .map_err(|e| Problem::io("Cannot reopen the private directory", e))?;
    private(&new)?;
    sync_dir(dir)?;
    Ok(new)
}

fn destination(path: &Path) -> Result<PathBuf> {
    let abs = std::path::absolute(path).map_err(|e| Problem::io("Invalid storage location", e))?;
    if abs.components().any(|c| matches!(c, Component::ParentDir)) || abs.file_name().is_none() {
        return Err(Problem::blocked(
            "Choose an unambiguous named destination without parent traversal.",
        ));
    }
    Ok(abs)
}

pub(crate) fn create_file(dir: &Dir, name: &str, readback: bool) -> Result<File> {
    if !component_ok(name) {
        return Err(Problem::blocked("Invalid storage file name."));
    }
    let mut opts = OpenOptions::new();
    opts.read(readback)
        .write(true)
        .create_new(true)
        .follow(FollowSymlinks::No);
    #[cfg(unix)]
    cap_std::fs::OpenOptionsExt::mode(&mut opts, 0o600);
    dir.open_with(name, &opts)
        .map_err(|e| Problem::io("Cannot create a new private file", e))
}

fn put(dir: &Dir, name: &str, data: &[u8]) -> Result<()> {
    let mut f = create_file(dir, name, false)?;
    f.write_all(data)
        .and_then(|_| f.sync_all())
        .map_err(|e| Problem::io("Failed to persist a private artifact", e))?;
    sync_dir(dir)
}

pub struct Journal {
    file: File,
    // Only a read-only local session may postpone the first file + name
    // barrier. Any synchronous frame, even on error, must discharge both.
    pending_directory: Option<Dir>,
    seq: u32,
    previous: [u8; 32],
    written: usize,
}
fn damaged() -> Problem {
    Problem::recovery("Journal integrity or sequence check failed. No automatic replay or export.")
}
fn chain(data: &[u8]) -> [u8; 32] {
    use sha2::{Digest, Sha256};
    Sha256::digest(data).into()
}

#[cfg(test)]
fn encode_frame(record: &impl Serialize, seq: u32, previous: &[u8; 32]) -> Result<Vec<u8>> {
    frames::encode(record, seq, previous, LIMIT)
}

impl Journal {
    /// Leave room for a prepared receipt, delivery and effect settlements.
    /// No model call should consume the last space for recording its result.
    pub(crate) fn admit_decision(&self, receipt: &Receipt) -> Result<()> {
        if LIMIT.saturating_sub(self.written) < DELIVERY_RESERVE {
            return Err(Problem::exhausted(
                "Journal space is low. Stopped before the next model request.",
            ));
        }
        // On long tasks, sample the actual encoded size without allocating a
        // second receipt. Leave headroom between samples. Exact frame and
        // journal limits remain enforced at write time for every record.
        let turns = receipt.usage.decisions;
        if turns >= 32 && turns.is_multiple_of(16) {
            frames::check_delivery_space(&JournalRecord::Prepared {
                receipt: frames::prepared(receipt),
            })?;
        }
        Ok(())
    }

    pub fn append(&mut self, record: &Record) -> Result<()> {
        self.write_record(record, true)
    }

    /// Write the observation immediately. A successful pure text lookup has
    /// no effect to reconcile. Its digest can share the next durability barrier
    /// with an intent, a private revision or the prepared receipt. A crash
    /// before that barrier leaves no usable delivery or external dispatch.
    pub fn check(
        &mut self,
        frozen: &Frozen,
        evidence: &Evidence,
        grade: &Grade,
        retry_test: Option<u8>,
    ) -> Result<()> {
        if evidence.revision != grade.revision
            || evidence.contract != frozen.id
            || grade.contract != frozen.id
            || (retry_test.is_some() && retry_test != frozen.failed_regression(grade))
        {
            return Err(damaged());
        }
        let abbreviated = evidence.host_rejection || evidence.stopped_after.is_some();
        if abbreviated == grade.not_run.is_empty()
            || (abbreviated && grade.failures.is_empty())
            || (evidence.host_rejection && !frozen.plan.has_structure())
            || evidence.stopped_after.is_some_and(|n| {
                grade.baseline
                    || n == 0
                    || usize::from(n) >= frozen.plan.members()
                    || usize::from(n) != evidence.observed.rows.len()
            })
        {
            return Err(damaged());
        }
        let pure_pass = matches!(frozen.plan, Contract::Text { .. }) && grade.complete_pass();
        let record = Record::Check {
            revision: evidence.revision.clone(),
            evidence: hash_json("bolt.evidence/1", evidence),
            host_rejection: evidence.host_rejection,
            stopped_after: evidence.stopped_after,
            retry_test,
        };
        self.write_record(&record, !pure_pass)
    }

    fn write_record(&mut self, record: &JournalRecord<impl Serialize>, sync: bool) -> Result<()> {
        self.append_value(record, sync)
    }
    fn append_value(&mut self, record: &impl Serialize, sync: bool) -> Result<()> {
        // The encoded byte quota bounds both disk use and the u32 sequence.
        // A fixed record count would silently cap open-ended chat turns.
        let frame = frames::encode(
            record,
            self.seq + 1,
            &self.previous,
            LIMIT.saturating_sub(self.written),
        )?;
        self.file
            .write_all(&frame)
            .and_then(|_| if sync { self.file.sync_all() } else { Ok(()) })
            .map_err(|_| {
                Problem::recovery("A required journal write or sync failed. Dispatch stopped.")
            })?;
        if sync && let Some(directory) = &self.pending_directory {
            sync_dir(directory)?;
            self.pending_directory = None;
        }
        self.seq += 1;
        self.previous = chain(&frame);
        self.written += frame.len();
        Ok(())
    }
}

pub struct Store {
    dir: Dir,
    // All cooperating operations retain a shared lock. Maintenance
    // requires exclusive access, including to private revision parents.
    #[cfg(unix)]
    _lease: std::fs::File,
}
impl Store {
    pub(crate) fn into_dir(self) -> Dir {
        self.dir
    }

    pub fn open(location: Option<&Path>, source: Option<&Path>, create: bool) -> Result<Self> {
        Self::open_with(location, source, create, false)
    }
    fn open_with(
        location: Option<&Path>,
        source: Option<&Path>,
        create: bool,
        exclusive: bool,
    ) -> Result<Self> {
        let path = match location {
            Some(path) => path.to_path_buf(),
            None => default_root()?,
        };
        let full = destination(&path)?;
        let mut parent = full.as_path();
        let mut needed = vec![];
        while create
            && !parent
                .try_exists()
                .map_err(|e| Problem::io("Cannot inspect the state directory", e))?
        {
            if needed.len() > 12 {
                return Err(Problem::blocked("Too many missing state directories."));
            }
            needed.push(
                parent
                    .file_name()
                    .and_then(|s| s.to_str())
                    .ok_or_else(|| Problem::blocked("Invalid state path."))?,
            );
            parent = parent.parent().unwrap();
        }
        let (location, mut dir) = root(parent)?;
        excludes(source, &location, &dir)?;
        for name in needed.iter().rev() {
            dir = create_directory(&dir, name)?;
        }
        private(&dir)?;
        #[cfg(unix)]
        let lease = {
            let file = dir
                .open(".")
                .map_err(|e| Problem::io("Cannot open state lease", e))?
                .into_std();
            (if exclusive { file.try_lock() } else { file.try_lock_shared() })
                .map_err(|_|Problem::blocked("Private state is busy or its reader lock is unavailable. No maintenance can overlap active tasks."))?;
            file
        };
        #[cfg(not(unix))]
        if exclusive {
            return Err(Problem::blocked(
                "Exclusive state maintenance is unavailable on this platform.",
            ));
        }
        Ok(Self {
            dir,
            #[cfg(unix)]
            _lease: lease,
        })
    }
    fn existing(location: Option<&Path>, project: Option<&Path>) -> Result<Option<Self>> {
        let location = match location {
            Some(p) => p.to_owned(),
            None => default_root()?,
        };
        let path = destination(&location)?;
        if !path
            .try_exists()
            .map_err(|e| Problem::io("Cannot inspect task history", e))?
        {
            return Ok(None);
        }
        Self::open(Some(&path), project, false).map(Some)
    }

    /// A directory scan keeps only the newest N IDs. Replay one journal at
    /// a time and never read projects or rerun tools just to show history.
    pub fn recent(location: Option<&Path>, limit: usize, clock: &Clock) -> Result<Vec<Value>> {
        let Some(store) = Self::existing(location, None)? else {
            return Ok(vec![]);
        };
        let latest = recent::newest(&store.dir, limit, clock)?;
        let mut result = Vec::with_capacity(latest.len());
        for id in latest {
            clock.guard()?;
            let item = match store.read(&id) {
                Ok(r) => json!({"task":id,"intent":r.intent,"provider":r.provider,
                    "recorded":r.status,"started_ms":r.started_ms,"patch_bytes":r.display_patch().len(),
                    "files":r.scope.entries.len(),"first_path":r.scope.entries.keys().next(),
                    "pending":r.outstanding(),"same_build":r.checker==contract::checker_id()}),
                Err(_) => {
                    json!({"task":id,"recorded":"unknown","note":"Running, incomplete or unreadable journal. Inspect with nymcode review."})
                }
            };
            result.push(item);
        }
        Ok(result)
    }

    pub fn begin(&self, r: &Receipt, attached: bool) -> Result<Journal> {
        if r.limits.no_history || !valid_hex(&r.task, 32) {
            return Err(damaged());
        }
        let pages = frames::paged(&r.scope);
        let start = Record::Start {
            task: r.task.clone(),
            binding: r.binding(),
            guard: watermark::ManagedRoot::from_receipt(r),
            base: r.scope.revision.clone(),
        };
        if pages {
            // Fail before creating a journal, attaching a session or sending
            // a request if the complete frozen selection cannot be recorded.
            frames::check_project_space(&start, r)?;
        }
        let file = create_file(&self.dir, &format!("{}.nymcode", r.task), true)?.into_std();
        file.try_lock()
            .map_err(|_| Problem::recovery("Cannot lock the new task journal."))?;
        let local = !attached && r.local_read();
        let mut writer = Journal {
            file: File::from_std(file),
            pending_directory: if local {
                Some(
                    self.dir
                        .try_clone()
                        .map_err(|e| Problem::io("Cannot retain the journal directory", e))?,
                )
            } else {
                None
            },
            seq: 0,
            previous: [0; 32],
            written: 0,
        };
        // Start and the immutable pages share a single durability barrier.
        // The caller receives a writer only after all metadata fits and any
        // required file and directory syncs have completed.
        writer.write_record(&start, !local && !pages)?;
        if pages {
            frames::visit_pages(&r.scope, |page, last| {
                writer.append_value(page, !local && last)
            })?;
        }
        if !local {
            sync_dir(&self.dir)?;
        }
        Ok(writer)
    }
    pub fn read(&self, task: &str) -> Result<Receipt> {
        let (r, _) = self.load(task)?;
        r.authority()?;
        Ok(r)
    }

    // Current saves keep the intent and settlement in the original locked
    // journal. Older tasks used two sidecars. A remaining private backup is
    // also a recovery hold when neither marker survives.
    fn observe_install(&self, r: &mut Receipt) {
        let task = &r.task;
        if let Some(index) = r.install_index.as_deref() {
            if r.host == Some(true)
                && r.install_identity.is_some()
                && self.validate_originals(r, index).is_ok()
            {
                return;
            }
            r.host = None;
            r.install_identity = None;
            r.issue(Problem::recovery(
                "Installation interrupted or originals inconsistent. Inspect the checkout and private backups.",
            ));
            return;
        }
        let intent = retention::bytes(&self.dir, &format!("{task}.install"), 64);
        let done = retention::bytes(&self.dir, &format!("{task}.installed"), 132);
        r.host = Some(false);
        r.install_identity = None;
        match (intent, done) {
            (Ok(None), Ok(None))
                if r.patch.is_empty()
                    || !r.scope.inventory.project
                    || matches!(
                        retention::exists(&self.dir, &format!("{task}-original")),
                        Ok(false)
                    ) =>
            {
                return;
            }
            (Ok(Some(expected)), Ok(Some(value)))
                if expected == r.revision.as_bytes()
                    && !r.patch.is_empty()
                    && r.scope.inventory.project
                    && r.host_commands.is_none()
                    && !r.outstanding()
                    && matches!(r.status, Status::Verified | Status::Partial) =>
            {
                if value == expected {
                    // Prior releases wrote just the revision. They still
                    // require live postimage validation before use.
                    r.host = Some(true);
                    return;
                }
                if let Ok(text) = std::str::from_utf8(&value)
                    && let Some((revision, identity)) =
                        text.strip_prefix("v2:").and_then(|v| v.split_once(':'))
                    && revision == r.revision
                    && valid_hex(identity, 64)
                {
                    r.host = Some(true);
                    r.install_identity = Some(identity.to_owned());
                    return;
                }
            }
            _ => (),
        }
        r.host = None;
        r.issue(Problem::recovery(
            "Installation interrupted or inconsistent. Inspect the checkout and private backups.",
        ));
    }
    fn load(&self, task: &str) -> Result<(Receipt, Option<Dispatch>)> {
        self.read_records(task, |_| {})?.complete()
    }
    fn read_records(&self, task: &str, mut visit: impl FnMut(&Record)) -> Result<Replay> {
        if !valid_hex(task, 32) {
            return Err(Problem::blocked("Use the full task ID."));
        }
        crate::source::with_journal(
            &self.dir,
            &format!("{task}.nymcode"),
            LIMIT,
            |file, length| {
                let mut replay = validate_frames(task, Frames::new(file, length), &mut visit)?;
                if let Replay::Complete(receipt, _) = &mut replay {
                    self.observe_install(receipt);
                }
                Ok(replay)
            },
        )
    }
}

fn no_install() -> Option<bool> {
    Some(false)
}
fn zero(n: &u32) -> bool {
    *n == 0
}
#[derive(Debug, Default, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Usage {
    pub decisions: u32,
    pub codex_invocations: u32,
    #[serde(default)]
    pub chatgpt_requests: u32,
    #[serde(default, skip_serializing_if = "zero")]
    pub local_requests: u32,
    /// One durable MCP exchange attempt, distinct from provider decisions.
    #[serde(default, skip_serializing_if = "zero")]
    pub mcp_requests: u32,
    pub reported_turns: u32,
    pub input_tokens: u64,
    pub cached_input_tokens: u64,
    pub output_tokens: u64,
    pub guest_attempts: u32,
    pub checks: u32,
    pub edits: u32,
    pub invalid_actions: u32,
    pub repeated_reads: u32,
    pub api_key_calls: u32,
    pub billed_microusd: Option<u64>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub estimates: Vec<meter::Line>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub help: Vec<crate::guidance::Note>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub coaching: Option<crate::guidance::Coaching>,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Parent {
    pub task: String,
    pub revision: String,
    pub status: Status,
    pub elapsed_us: u64,
    pub decisions: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub branch: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub prior_check: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub regrade: Option<regrade::Regrade>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub extension: Option<regrade::Prefix>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ChatGptPlan {
    // The user-selected local alias and requested model. No account
    // identifier, access credentials or inference response are persisted.
    pub profile: String,
    pub model: String,
    // Absent by default to keep existing receipts and authorization hashes exact.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub prefix_cache: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Receipt {
    #[serde(skip, default = "no_install")]
    pub(crate) host: Option<bool>,
    #[serde(skip)]
    pub(crate) install_identity: Option<String>,
    #[serde(skip)]
    pub(crate) install_index: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) host_commands: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) sandbox: Option<Box<crate::sandbox::Report>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub addons: Option<Box<crate::addons::Plan>>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub pins: Vec<crate::source::scan::Pin>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub follow: Option<follow::Follow>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub session: Option<session::Anchor>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub recipe: Option<Box<crate::recipe::Binding>>,
    pub task: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub parent: Option<Parent>,
    pub goal_digest: String,
    pub intent: String,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub explain_change: bool,
    pub provider: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub chatgpt: Option<ChatGptPlan>,
    // Private, project-scoped comparison only. Not part of the public plan.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub registration: Option<crate::provider::chatgpt::Registration>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bedrock: Option<crate::provider::bedrock::Plan>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bedrock_pin: Option<Box<crate::provider::bedrock::CredentialPin>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub local: Option<crate::provider::local::Plan>,
    pub checker: String,
    pub scope: std::sync::Arc<Scope>,
    pub frozen: Option<Frozen>,
    pub started_ms: u64,
    pub elapsed_us: u64,
    pub limits: Limits,
    pub revision: String,
    pub patch: String,
    pub before: Option<Evidence>,
    pub after: Option<Evidence>,
    #[serde(default, skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub first_tests: std::collections::BTreeMap<String, u8>,
    // An expanded fork must retain the fresh observations on the restored
    // revision after a subsequent edit replaces the final candidate.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub restored: Option<Box<Evidence>>,
    pub usage: Usage,
    pub trace: Trace,
    pub status: Status,
    pub problems: Vec<Problem>,
    pub answer: String,
    pub refs: Vec<Value>,
    pub pending: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub launcher: Option<LauncherLease>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub lookups: Vec<crate::obligation::Lookup>,
}
impl Receipt {
    // One immutable selection and no execution, billing, or mutation. An
    // interrupted lookup can only be rerun, never resumed as a delivery.
    pub(crate) fn local_read(&self) -> bool {
        self.intent == "ask"
            && self.provider == "session"
            && self.frozen.is_none()
            && self.parent.is_none()
            && !self.outstanding()
            && self.patch.is_empty()
            && self.revision == self.scope.revision
            && self.scope.entries.values().all(|e| !e.writable)
            && self.usage.edits == 0
            && self.usage.checks == 0
            && self.usage.guest_attempts == 0
            && self.usage.mcp_requests == 0
            && !self.addons.as_ref().is_some_and(|a| a.uses_mcp())
            && self.usage.codex_invocations == 0
            && self.usage.chatgpt_requests == 0
            && self.usage.local_requests == 0
            && self.usage.api_key_calls == 0
    }
    fn binding(&self) -> String {
        let task = (
            &self.task,
            &self.goal_digest,
            &self.intent,
            &self.provider,
            &self.checker,
            &self.scope,
            &self.frozen,
            &self.limits,
            self.started_ms,
        );
        let base = if frames::paged(&self.scope) {
            frames::streamed_digest("bolt.authorized-task/1", &task)
                .expect("typed value is serializable")
        } else {
            hash_json("bolt.authorized-task/1", &task)
        };
        let base = if let Some(report) = &self.sandbox {
            match &report.prior {
                None => hash_json("bolt.sandbox.task/1", &base),
                Some(draft) => hash_json("bolt.sandbox.follow/1", &(&base, draft)),
            }
        } else if self.host_commands.is_some() {
            hash_json("bolt.host.task/1", &base)
        } else {
            base
        };
        let base = match &self.addons {
            Some(selection) => hash_json("bolt.addons/1", &(&base, selection)),
            None => base,
        };
        let base = match &self.recipe {
            Some(rule) => hash_json("bolt.recipe/1", &(&base, rule)),
            None => base,
        };
        let base = if self.explain_change {
            hash_json("bolt.explain/1", &base)
        } else {
            base
        };
        let base = match &self.chatgpt {
            Some(plan) => hash_json("bolt.chatgpt.plan/1", &(&base, plan)),
            None => base,
        };
        let base = match &self.registration {
            Some(registration) => hash_json("bolt.chatgpt.registration/1", &(&base, registration)),
            None => base,
        };
        let base = match &self.local {
            Some(p) => hash_json("bolt.local.plan/1", &(&base, p)),
            None => base,
        };
        let base = match &self.bedrock {
            Some(p) => hash_json("bolt.bedrock.plan/1", &(&base, p)),
            None => base,
        };
        let base = match &self.bedrock_pin {
            Some(pin) => hash_json("bolt.bedrock.pin/1", &(&base, pin)),
            None => base,
        };
        let base = if self.pins.is_empty() {
            base
        } else {
            hash_json("bolt.matched-scans/1", &(&base, &self.pins))
        };
        let base = match &self.follow {
            Some(selection) => hash_json("bolt.follow/1", &(&base, selection)),
            None => base,
        };
        let base = match &self.session {
            Some(anchor) => hash_json("bolt.session-turn/1", &(&base, anchor)),
            None => base,
        };
        match &self.parent {
            Some(origin) => hash_json("bolt.fork/1", &(&base, origin)),
            None => base,
        }
    }
    pub fn issue(&mut self, p: Problem) {
        if !self.problems.contains(&p) {
            self.problems.push(p);
        }
        self.status = self
            .problems
            .iter()
            .map(|p| p.status)
            .min_by_key(|s| s.priority())
            .unwrap();
    }
    /// After the post-response guard a cited project answer only needs
    /// validation against the immutable bytes to write Prepared. This frame
    /// cannot deliver an answer. These providers always perform both fresh
    /// checks in Journal::commit, before and after durable Delivery.
    pub(crate) fn prepare_delivery(&mut self, clock: &Clock, original: &Original) {
        if self.status == Status::Answered
            && self.problems.is_empty()
            && self.scope.inventory.project
            && self.host_commands.is_none()
            && matches!(self.provider.as_str(), "local" | "chatgpt" | "bedrock")
            && self.revision == self.scope.revision
            && self.patch.is_empty()
            && self.usage.edits == 0
            && self.usage.checks == 0
        {
            self.check_delivery(clock, |r| {
                r.basis()?;
                r.validate_evidence(original, Some(original))
            });
        } else {
            self.refresh(clock, original);
        }
    }

    pub fn refresh(&mut self, clock: &Clock, original: &Original) {
        self.check_delivery(clock, |r| r.current_with(Some(original)));
    }

    fn check_delivery(&mut self, clock: &Clock, validate: impl FnOnce(&Self) -> Result<()>) {
        let (elapsed, guard) = clock.observation();
        self.elapsed_us = self.elapsed_us.max(elapsed);
        if let Err(p) = guard {
            self.issue(p);
        }
        if let Err(p) = validate(self) {
            self.issue(p);
        }
        let (elapsed, guard) = clock.observation();
        self.elapsed_us = self.elapsed_us.max(elapsed);
        if let Err(p) = guard {
            self.issue(p);
        }
    }
    pub fn grade(&self, base: bool) -> Result<Grade> {
        let missing = || Problem::partial("No complete observations for this revision.");
        let contract = self.frozen.as_ref().ok_or_else(missing)?;
        let (e, rev) = if base {
            (&self.before, &self.scope.revision)
        } else {
            (&self.after, &self.revision)
        };
        contract.grade(
            e.as_ref().ok_or_else(missing)?,
            rev,
            base,
            self.before.as_ref(),
        )
    }
    pub fn current(&self) -> Result<()> {
        self.current_with(None)
    }

    fn basis(&self) -> Result<()> {
        self.authority()?;
        if self.outstanding() {
            return Err(Problem::recovery(
                "Unresolved external effect. No retry or export.",
            ));
        }
        let now = wall_ms();
        if now < self.started_ms
            || now - self.started_ms >= 7 * 86400 * 1000
            || self.checker != contract::checker_id()
        {
            return Err(Problem::stale(
                "The build or seven-day evidence window changed.",
            ));
        }
        Ok(())
    }
    /// Recover both sides from the current checkout and exact patch. Keep
    /// current() base-only for forks, regrades and other preimage operations.
    fn checked_postimage(&self) -> Result<(Files, Files, String)> {
        self.basis()?;
        let (files, id) = self.scope.postimage(&self.revision)?;
        if self
            .install_identity
            .as_ref()
            .is_some_and(|saved| *saved != id)
        {
            return Err(Problem::stale("A saved project file changed identity."));
        }
        let original = edit::recover_base(&self.scope, &files, &self.patch)?;
        self.validate_evidence(&original, None)?;
        Ok((original, files, id))
    }

    fn review_identity(&self) -> Result<Option<String>> {
        if self.host == Some(true) {
            self.checked_postimage().map(|(_, _, id)| Some(id))
        } else {
            self.current()?;
            Ok(None)
        }
    }

    fn current_with(&self, live: Option<&Original>) -> Result<()> {
        self.basis()?;
        // Each delivery barrier reopens every input. During a live task we
        // can compare bytes directly. Recovery has no such trusted witness.
        let rebuilt;
        let base: &Files = match live {
            Some(original) => {
                self.scope.guard(original)?;
                original
            }
            None => {
                rebuilt = self.scope.revalidate()?;
                &rebuilt
            }
        };
        self.validate_evidence(base, live)
    }
    fn validate_evidence(&self, base: &Files, live: Option<&Original>) -> Result<()> {
        self.checked_candidate(base, live).map(drop)
    }
    fn checked_candidate(&self, base: &Files, live: Option<&Original>) -> Result<Option<Files>> {
        self.validate_regrade()?;
        if let Some(selection) = &self.follow {
            if self.parent.is_some() || self.task == selection.task || self.provider == "none" {
                return Err(damaged());
            }
            selection.validate(base)?;
        }
        let mut candidate = None;
        if let Some(f) = &self.frozen {
            f.current(base)?;
            f.plan.check_scope(&self.scope)?;
            if let Some(e) = &self.before
                && !f.plan.host_rows_match(&self.scope, base, e)?
            {
                return Err(damaged());
            }
        }
        if !self.patch.is_empty() {
            let files = edit::apply(&self.scope, base, &self.patch)?;
            if let Some(recipe) = self.recipe.as_ref() {
                recipe.verify(self, base, &files)?;
            }
            let id = match live {
                Some(original) => self.scope.private_id(&files, original)?,
                None => self.scope.version(&files)?,
            };
            if id != self.revision || self.revision == self.scope.revision {
                return Err(damaged());
            }
            if self.status == Status::Verified
                && self.explain_change
                && (self.answer.is_empty()
                    || !edit::cites_change(&self.refs, base, &files)
                    || !edit::valid_refs(&self.scope, &self.refs, &self.revision, &files))
            {
                return Err(damaged());
            }
            if let Some(f) = &self.frozen
                && let Some(e) = &self.after
                && !f.plan.host_rows_match(&self.scope, &files, e)?
            {
                return Err(damaged());
            }
            candidate = Some(files);
        } else if self.revision != self.scope.revision {
            return Err(damaged());
        }
        if self.status == Status::Verified {
            if self.patch.is_empty()
                || self.intent == "ask"
                || !self.problems.is_empty()
                || self.usage.checks < 2
                || self.usage.edits == 0
                || self.trace.first_valid_candidate_us.is_none()
                || self.limits.expired(self.elapsed_us)
                || self
                    .limits
                    .max_model_calls
                    .is_some_and(|n| self.usage.decisions > n)
                || self
                    .limits
                    .max_changes
                    .is_some_and(|n| self.usage.edits > n)
                || self
                    .limits
                    .max_guest_runs
                    .is_some_and(|n| self.usage.guest_attempts > u32::from(n))
                || (self.usage.api_key_calls != 0 && self.provider != "bedrock")
                || self.frozen.as_ref().is_some_and(|f| {
                    f.plan.vm() && (self.usage.guest_attempts as usize) < 2 * f.plan.members()
                })
            {
                return Err(damaged());
            }
            for base in [true, false] {
                let grade = self.grade(base)?;
                if !grade.complete_pass() {
                    return Err(damaged());
                }
            }
        }
        if self.status == Status::Answered
            && ((self.intent != "ask" && !self.chat_answer())
                || self.refs.is_empty()
                || !self.valid_host()
                || self.host_commands.is_some_and(|n| n != 0)
                || (self.host_commands.is_none()
                    && self.sandbox.is_none()
                    && !edit::valid_refs(&self.scope, &self.refs, &self.revision, base))
                || self.answer.is_empty()
                || !self.patch.is_empty())
        {
            return Err(damaged());
        }
        self.trace.validate(&self.task, self.elapsed_us)?;
        if !self.usage.reconciled(&self.trace, &self.provider, None) {
            return Err(damaged());
        }
        Ok(candidate)
    }
    /// Display only. Publication, verification and fork all use the ordinary
    /// patch and must never interpret virtual sandbox names as host paths.
    pub(crate) fn display_patch(&self) -> &str {
        self.sandbox
            .as_ref()
            .map_or(&self.patch, |report| &report.patch)
    }

    fn valid_host(&self) -> bool {
        if let Some(report) = &self.sandbox {
            return self.host_commands.is_none()
                && self.host == Some(false)
                && matches!(self.provider.as_str(), "local" | "chatgpt" | "bedrock")
                && (self.intent == "chat"
                    || (self.intent == "ask" && report.edits == 0 && report.runs.is_empty()))
                && self.scope.entries.is_empty()
                // The starting project is a pinned anchor with an empty
                // selection. Never authorize a frozen subtree in this grant.
                && self.scope.inventory.project
                && self.scope.inventory.directories.is_empty()
                && self.scope.inventory.globs.is_empty()
                && self.scope.inventory.omitted == 0
                && self.pins.is_empty()
                && self.addons.is_none()
                && self.recipe.is_none()
                && self.parent.is_none()
                && self.follow.is_none()
                && self.frozen.is_none()
                && self.before.is_none()
                && self.after.is_none()
                && self.limits.policy_id.is_none()
                && !self.limits.bare
                && !self.limits.no_history
                && !self.limits.group_launcher
                && !self.limits.task_launcher
                && self.status != Status::Verified
                && (self.status != Status::Answered
                    || (report.edits == 0 && report.runs.is_empty() &&
                    !self.trace.spans.iter().any(|s| s.operation=="sandbox_edit")))
                && self.trace.spans.iter().filter(|s| s.operation=="sandbox_edit" && s.outcome=="complete").count() == report.edits as usize
                && self.limits.max_changes.is_none_or(|n| report.edits <= n)
                && self
                    .limits
                    .max_guest_runs
                    .is_none_or(|n| report.runs.len() <= usize::from(n))
                && self.usage.edits == report.edits
                && self.usage.checks == 0
                && self.usage.guest_attempts as usize == report.runs.len()
                && self.patch.is_empty()
                && self.revision == self.scope.revision
                && report.prior.as_ref().is_none_or(|d|d.task!=self.task)
                && report.valid()
                && self.refs.len() <= 16
                && self.refs.iter().all(|v| {
                    v["sandboxed"] == true
                        && v["path"]
                            .as_str()
                            .is_some_and(|s| Path::new(s).is_absolute())
                        && v["line"].as_u64().is_some_and(|n| n > 0)
                        && v["revision"].as_str().is_some_and(|s| valid_hex(s, 64))
                });
        }
        let Some(count) = self.host_commands else {
            return true;
        };
        matches!(self.provider.as_str(), "local" | "chatgpt" | "bedrock")
            && (self.intent == "chat" || (self.intent == "ask" && count == 0))
            && self.scope.entries.is_empty()
            && self.frozen.is_none()
            && self.addons.is_none()
            && self.limits.policy_id.is_none()
            && !self.limits.bare
            && !self.limits.no_history
            && self.status != Status::Verified
            && (count == 0 || self.status != Status::Answered)
            && self.limits.max_changes.is_none_or(|n| count <= n)
            && self.patch.is_empty()
            && self.refs.len() <= 16
            && self.refs.iter().all(|v| {
                v["live"] == true
                    && v["path"]
                        .as_str()
                        .is_some_and(|s| Path::new(s).is_absolute())
                    && v["line"].as_u64().is_some_and(|n| n > 0)
                    && v["revision"].as_str().is_some_and(|s| valid_hex(s, 64))
            })
    }
    // Only an optional code or MCP span can hold the single MCP effect.
    // Match the exact reviewed invocation to both its intent and its revision.
    fn valid_mcp(&self, intent: Option<&(String, String, String)>) -> bool {
        let mut spans = self.trace.spans.iter().filter(|s| {
            matches!(s.operation.as_str(), "code" | "mcp") && s.metrics.effect_id.is_some()
        });
        let Some((effect, revision, request)) = intent else {
            return self.usage.mcp_requests == 0 && spans.next().is_none();
        };
        self.usage.mcp_requests == 1
            && self
                .addons
                .as_ref()
                .and_then(|p| p.mcp_request(&self.task, revision))
                .as_ref()
                == Some(request)
            && spans.next().is_some_and(|s| {
                &s.revision == revision && s.metrics.effect_id.as_ref() == Some(effect)
            })
            && spans.next().is_none()
    }
    pub(crate) fn valid_estimates(&self) -> bool {
        let Some(rates) = self.bedrock.as_ref().and_then(|p| p.rates.as_ref()) else {
            return self.usage.estimates.is_empty();
        };
        if self.usage.estimates.len() != self.usage.api_key_calls as usize
            || self.usage.billed_microusd.is_some()
        {
            return false;
        }
        let mut total = None;
        let mut observed = (0, 0, 0);
        let mut attempts = self
            .trace
            .spans
            .iter()
            .filter(|span| span.operation == "bedrock");
        // V1 receipts before per-request metrics had only the journal's
        // ordered settlements and aggregate totals. They remain historical:
        // never downgrade a mixed, current or cache-priced receipt to v1.
        let aggregate = rates.schema == "bolt.bedrock-budget/1"
            && self.checker != contract::checker_id()
            && self.usage.cached_input_tokens == 0
            && attempts
                .clone()
                .all(|s| s.metrics.effect_id.is_none() && s.metrics.tokens.is_none());
        for line in &self.usage.estimates {
            if !line.validate(rates)
                || total.is_some_and(|a| a != line.reservation.committed_before_microusd)
            {
                return false;
            }
            if let Some(e) = &line.observed {
                if !attempts.next().is_some_and(|span| {
                    aggregate
                        || (span.metrics.effect_id.as_ref() == Some(&line.effect)
                            && span.metrics.tokens.is_some_and(|t| e.matches(t)))
                }) {
                    return false;
                }
                total = Some(line.reservation.committed_before_microusd + e.estimated_microusd);
                observed.0 += e.input;
                observed.1 += e.output;
                observed.2 += 1;
            } else if self.pending.as_ref() != Some(&line.effect) {
                return false;
            }
        }
        if self.pending.is_some() {
            return true;
        }
        if attempts.next().is_some() {
            return false;
        }
        observed
            == (
                self.usage.input_tokens,
                self.usage.output_tokens,
                self.usage.reported_turns,
            )
    }
    pub fn public(&self) -> Value {
        self.public_view(true)
    }

    pub(crate) fn public_view(&self, inline_scope: bool) -> Value {
        let mut usage = json!(self.usage);
        if !self.usage.help.is_empty() {
            usage.as_object_mut().unwrap().remove("help");
        }
        self.usage
            .project_tokens(&self.trace, &self.provider, &mut usage);
        // A stale receipt from another build cannot establish which image
        // it used from this binary's constants.
        let known_guest = (self.frozen.as_ref().is_some_and(|f| f.plan.vm())
            || self.sandbox.as_ref().is_some_and(|s| !s.runs.is_empty()))
            && self.checker == contract::checker_id();
        let billing = match self.provider.as_str() {
            "none" => "No provider.",
            "bedrock" => crate::provider::bedrock::BILLING,
            "local" => crate::provider::local::BILLING,
            "chatgpt" => crate::provider::chatgpt::BILLING,
            "codex" => {
                "ChatGPT login required. CLI reports usage separately. Account charges and remaining quota unknown."
            }
            _ => {
                "Client controls the account. Client inference, tokens and billing are unobserved by NymCode."
            }
        };
        let mut result = json!({"schema":"bolt.receipt/1","history":if self.limits.no_history {"none"} else {"journal"},"task":self.task,"parent":self.parent,"intent":self.intent,"provider":self.provider,
            "policy":contract::POLICY,"recipe":self.recipe,"checker":self.checker,"contract":self.frozen.as_ref().map(|f|&f.id),
            "scope":if inline_scope { self.scope.paths() } else { Vec::new() },"inventory":self.scope.inventory,"base":self.scope.revision,"candidate":if self.patch.is_empty(){None}else{Some(&self.revision)},
            "patch_bytes":self.patch.len(),"patch_digest":hash_json("bolt.patch/1",&self.patch),
            "before":self.grade(true).ok(),"after":self.grade(false).ok(),"status":self.status,"exit":self.status.code(),
            "host_changes":self.host,"reasons":self.problems,"unresolved_effects":self.unresolved_effects(),
            "elapsed_us":self.elapsed_us,"first_eligible_us":self.trace.first_valid_candidate_us,
            "started_ms":self.started_ms,"limits":self.limits,"usage":usage,"billing":billing,
            "runner":known_guest.then_some(crate::guest::IMAGE),
            "guest_profile":known_guest.then_some(crate::guest::PROFILE),
            "memory":self.trace.memory,"longest":self.trace.longest(),"critical_path":self.trace.path(self.elapsed_us),"review":"pending",
            "answer":self.answer,"references":self.refs,"explain_change":self.explain_change,
            "obligations":self.obligation_summary(),
            "scope_limit":self.frozen.as_ref().map(|f|f.plan.limitation()).unwrap_or("No executable acceptance contract.")});
        if let Some(sandbox) = &self.sandbox {
            result["sandboxed"] = json!({"verified":false,"prior":sandbox.prior,"private_edits":sandbox.edits,
                "changed_files":sandbox.changes.len(),"patch_bytes":sandbox.patch.len(),
                "digest":sandbox.digest(),"guest_attempts":sandbox.runs.len(),
                "script_exits":self.trace.spans.iter().filter(|s|s.operation=="sandbox").map(|s|s.metrics.script_exit).collect::<Vec<_>>()});
        }
        if let Some(n) = self.host_commands {
            result["host_commands"] = json!(n);
            if n > 0 {
                result["host_changes"] = Value::Null;
            }
        }
        if !self.first_tests.is_empty() {
            result["first_tests"] = json!(&self.first_tests);
        }
        if let Some(slot) = self.frozen.as_ref().and_then(|f| f.answered) {
            result["answered_case"] = json!(slot);
        }
        if !self.pins.is_empty() {
            result["matched_scans"] = json!(self.pins);
        }
        if let Some(plan) = &self.addons {
            result["addons"] = json!(plan);
        }
        if let Some(selection) = &self.follow {
            result["follow"] = json!(selection);
        }
        if let Some(session) = &self.session {
            result["session"] = session.public();
        }
        if !self.usage.help.is_empty() {
            result["interventions"] =
                Value::Array(self.usage.help.iter().map(|n| n.public()).collect());
        }
        if self.intent == "probe" {
            result["probe"] = json!({"route":"guest","fixture":"lanes",
                "guest_verified": self.status == Status::Verified,
                "entitlement":"unknown","inference":false});
        }
        if let Some(p) = &self.bedrock {
            result["bedrock"] = json!(p);
            if p.rates.is_some() {
                let est = &self.usage.estimates;
                result["usage"]["estimated_microusd"] = json!(
                    est.iter()
                        .filter_map(|e| e.observed.as_ref())
                        .map(|e| e.estimated_microusd)
                        .sum::<u64>()
                );
                result["usage"]["held_microusd"] = json!(
                    est.iter()
                        .filter(|e| e.observed.is_none())
                        .map(|e| e.reservation.reserved_microusd)
                        .sum::<u64>()
                );
                result["billing"] = json!(
                    "Operator rates applied to reported tokens. Unknown AWS invoice. Local estimates only."
                );
            }
        }
        if let Some(plan) = &self.chatgpt {
            result["chatgpt"] = json!(plan);
        }
        if let Some(plan) = &self.local {
            result["local"] = json!(plan);
            result["local"]["fixture"] = json!(plan.fixture());
        }
        result
    }
}

// Recovery owns a decoded receipt. At commit we can serialize an immutable
// borrow through exactly the same tagged representation.
pub type Record = JournalRecord<Box<Receipt>>;

#[derive(Debug, Serialize, Deserialize)]
#[serde(tag = "event", rename_all = "snake_case", deny_unknown_fields)]
pub enum JournalRecord<R> {
    Start {
        task: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        guard: Option<watermark::ManagedRoot>,
        binding: String,
        base: String,
    },
    Launcher {
        lease: LauncherLease,
    },
    Retired {
        effect: String,
    },
    Intent {
        effect: String,
        operation: String,
        revision: String,
        request: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        engine: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        reservation: Option<meter::Reservation>,
    },
    GuestMember {
        effect: String,
        index: usize,
        request: String,
        revision: String,
    },
    Settled {
        effect: String,
        outcome: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        estimate: Option<meter::Estimate>,
    },
    Revision {
        revision: String,
        patch: String,
    },
    Check {
        revision: String,
        evidence: String,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        host_rejection: bool,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        stopped_after: Option<u8>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        retry_test: Option<u8>,
    },
    // decode_record reads the receipt directly from its typed envelope.
    #[serde(skip_deserializing)]
    Prepared {
        receipt: R,
    },
    Delivery {
        elapsed_us: u64,
        issues: Vec<Problem>,
        digest: String,
    },
    Withheld {
        elapsed_us: u64,
        issues: Vec<Problem>,
        digest: String,
    },
    Installing {
        revision: String,
        originals: String,
    },
    Installed {
        identity: String,
        timing: crate::runtime::SaveTiming,
    },
}

fn decode_record(body: &[u8]) -> Result<Record> {
    // Serde also accepts positional arrays for internally tagged enums.
    // All BH3 records must be JSON objects with an explicit event field.
    if !body.trim_ascii_start().starts_with(b"{") {
        return Err(damaged());
    }
    // Internally tagged enums otherwise buffer the entire receipt, including
    // all embedded source and patches, before decoding it a second time.
    // The prefix is only a fast dispatch hint. Noncanonical field order and
    // escaped event names take the slower path through the same strict type.
    if !body.starts_with(br#"{"event":"prepared""#)
        && let Ok(record) = serde_json::from_slice(body)
    {
        return Ok(record);
    }
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Prepared {
        event: String,
        receipt: Box<Receipt>,
    }
    let Prepared { event, receipt } = serde_json::from_slice(body).map_err(|_| damaged())?;
    if event != "prepared" {
        return Err(damaged());
    }
    Ok(Record::Prepared { receipt })
}

impl Journal {
    fn withdraw(&self, cut: u64) -> Problem {
        if self
            .file
            .set_len(cut)
            .and_then(|()| self.file.sync_all())
            .is_err()
            || self
                .pending_directory
                .as_ref()
                .is_some_and(|dir| sync_dir(dir).is_err())
        {
            Problem::recovery(
                "Delivery and recovery sync failed. Storage state is uncertain. Do not use this journal.",
            )
        } else {
            Problem::recovery("Delivery could not be persisted. The incomplete task is withheld.")
        }
    }

    fn validate(&mut self, store: &Store, receipt: &Receipt) -> Result<()> {
        let name = format!("{}.nymcode", receipt.task);
        let replay = crate::source::with_written(
            &store.dir,
            &name,
            &mut self.file,
            self.written,
            |file, length| {
                replay_frames(
                    &receipt.task,
                    Frames::new(file, length),
                    &mut |_| {},
                    frames::ProjectPages::checking(&receipt.scope),
                )
            },
        )?;
        if replay.complete()?.0 != *receipt {
            return Err(damaged());
        }
        if let Some(index) = &receipt.install_index {
            // The same check runs before the first swap, after settlement
            // sync and on every later review. A final failure withdraws only
            // the settlement, leaving the original intent on hold.
            store.validate_originals(receipt, index)?;
        }
        Ok(())
    }

    // Leave the caller holding the exclusively locked journal until a
    // possible Trusted install has settled. A concurrent reader must never
    // observe a private receipt in the gap before a project write intent.
    pub fn commit(
        mut self,
        r: &mut Receipt,
        clock: &Clock,
        store: &Store,
        original: &Original,
        mut grant: impl FnMut() -> Result<()>,
    ) -> Result<Self> {
        // A crash before Delivery is never an authorization to use Prepared.
        // Only a successful pure lookup with exactly the Start frame may
        // share this barrier. It was just validated by run(). Nothing is
        // dispatched, installed or announced between these two records.
        let grouped = self.seq == 1
            && self.pending_directory.is_some()
            && r.status == Status::Answered
            && r.problems.is_empty()
            && r.local_read();
        self.write_record(
            &JournalRecord::Prepared {
                receipt: frames::prepared(r),
            },
            !grouped,
        )?;
        let prior = r.problems.len();
        if !grouped {
            r.refresh(clock, original);
        }
        // Trust can change while syncing a large prepared receipt or
        // reading the checkout. Record any revocation before delivery.
        if let Err(problem) = grant() {
            r.issue(problem);
        }
        // A failed sync can leave the whole delivery visible in the page
        // cache. Roll back only our own delivery tail before a reader can
        // acquire the journal. Preserve every preceding intent and revision.
        let cut = self.written as u64;
        let digest =
            frames::receipt_digest("bolt.delivery/1", r).map_err(|_| self.withdraw(cut))?;
        if self
            .append(&Record::Delivery {
                elapsed_us: r.elapsed_us,
                issues: r.problems[prior..].to_vec(),
                digest,
            })
            .and_then(|_| self.validate(store, r))
            .is_err()
        {
            return Err(self.withdraw(cut));
        }
        let prior = r.problems.len();
        let elapsed = r.elapsed_us;
        r.refresh(clock, original);
        // A later failure gets the same durable Withheld barrier as
        // source drift. Both readers and publication see the stop.
        if let Err(problem) = grant() {
            r.issue(problem);
        }
        if r.problems.len() != prior {
            let digest =
                frames::receipt_digest("bolt.withheld/1", r).map_err(|_| self.withdraw(cut))?;
            if self
                .append(&Record::Withheld {
                    elapsed_us: r.elapsed_us,
                    issues: r.problems[prior..].to_vec(),
                    digest,
                })
                .and_then(|_| self.validate(store, r))
                .is_err()
            {
                return Err(self.withdraw(cut));
            }
        } else {
            // Keep exactly the elapsed value sealed into the delivered receipt.
            r.elapsed_us = elapsed;
        }
        Ok(self)
    }
}

fn add_issues(r: &mut Receipt, elapsed_us: u64, issues: Vec<Problem>) -> Result<()> {
    if elapsed_us < r.elapsed_us || issues.len() > 8 {
        return Err(damaged());
    }
    r.elapsed_us = elapsed_us;
    for issue in issues {
        if matches!(issue.status, Status::Answered | Status::Verified)
            || r.problems.contains(&issue)
        {
            return Err(damaged());
        }
        r.issue(issue);
    }
    if matches!(r.status, Status::Verified | Status::Answered)
        && (r.outstanding() || !r.problems.is_empty() || r.limits.expired(r.elapsed_us))
    {
        return Err(damaged());
    }
    Ok(())
}

struct Dispatch {
    engine: Option<String>,
    operation: String,
    request: String,
}
impl Replay {
    fn complete(self) -> Result<(Receipt, Option<Dispatch>)> {
        match self {
            Replay::Complete(receipt, dispatch) => Ok((*receipt, dispatch)),
            Replay::Prefix {
                launcher: Some(id),
                pending,
                ..
            } => {
                let other = pending
                    .map(|p| format!(" and effect {p}"))
                    .unwrap_or_default();
                Err(Problem::recovery(format!(
                    "Unconfirmed launcher {id}{other}. No automatic retry."
                )))
            }
            Replay::Prefix {
                pending: Some(id), ..
            } => Err(Problem::recovery(format!(
                "Unconfirmed effect {id}. No automatic retry."
            ))),
            Replay::Prefix { .. } => Err(damaged()),
        }
    }
}

// Only an ordinary delivery, optionally followed by a valid withdrawal,
// can leave this reducer as a receipt. Recovery can inspect the incomplete
// state but can never convert a prefix into a delivery.
enum Replay {
    Complete(Box<Receipt>, Option<Dispatch>),
    Prefix {
        pending: Option<String>,
        launcher: Option<String>,
        torn: bool,
    },
}

// Keep one copy of the replay state machine for delivery, history,
// retention and recovery. Both adapters borrow the caller's state. The
// reader is invoked on buffer refill and the visitor once per record.
fn validate_frames(
    task: &str,
    data: Frames<&mut dyn std::io::Read>,
    visit: &mut dyn FnMut(&Record),
) -> Result<Replay> {
    replay_frames(task, data, visit, frames::ProjectPages::default())
}

fn replay_frames(
    task: &str,
    mut data: Frames<&mut dyn std::io::Read>,
    visit: &mut dyn FnMut(&Record),
    mut pages: frames::ProjectPages<'_>,
) -> Result<Replay> {
    let mut managed_root = None;
    let mut dispatch = None;
    // Pages advance the physical integrity chain, never the logical sequence
    // seen by the recovery UI or the launcher/effect state machine.
    let mut physical = 0;
    let mut seq = 0;
    let mut previous = [0; 32];
    let mut binding = None;
    let mut current = String::new();
    let mut original = None;
    let mut holds = launcher::Holds::default();
    let mut pending = None;
    let mut candidate = None;
    let mut checked = std::collections::BTreeMap::new();
    let mut prepared = None;
    let mut effects = std::collections::BTreeSet::new();
    let mut delivered: Option<Receipt> = None;
    let mut revisions = std::collections::BTreeSet::new();
    let mut orders = order::Orders::default();
    let mut guest_groups = std::collections::BTreeMap::<String, String>::new();
    let mut guest_attempts = std::collections::BTreeMap::<String, Vec<String>>::new();
    let mut model_effects = vec![];
    let mut mcp_intent = None;
    let mut host_effects = Vec::new();
    let mut sandbox_runs = Vec::new();
    let mut codex_attempts = 0usize;
    let mut bedrock_attempts = 0usize;
    let mut lines = vec![];
    let mut chatgpt_attempts = 0usize;
    let mut local_attempts = 0usize;
    let mut edits = 0u32;
    let mut first_revision = None;
    while !data.is_empty() {
        physical += 1;
        let raw = data.next()?;
        let body = match frames::decode(raw, physical, &previous) {
            Ok(frame) => frame,
            Err(_) if physical > 1 && watermark::truncated(raw, physical, &previous) => {
                if let Some(r) = delivered.take()
                    && r.install_index.is_some()
                {
                    // A torn settlement can never release an intact intent.
                    return Ok(Replay::Complete(Box::new(r), dispatch));
                }
                return Ok(Replay::Prefix {
                    pending,
                    launcher: holds.held().map(|l| l.effect.clone()),
                    torn: true,
                });
            }
            Err(e) => return Err(e),
        };
        previous = chain(raw);
        if pages.consume(body, seq == 1)? {
            continue;
        }
        seq += 1;
        let mut record = decode_record(body)?;
        pages.restore(&mut record)?;
        visit(&record);
        if let Some(mut released) = delivered.take() {
            if released.install_index.is_some() {
                if let Record::Installed { identity, timing } = record
                    && data.is_empty()
                {
                    released.saved(identity, timing)?;
                    return Ok(Replay::Complete(Box::new(released), dispatch));
                }
                return Err(damaged());
            }
            if let Record::Installing {
                revision,
                originals,
            } = record
            {
                if !released.installable()
                    || revision != released.revision
                    || !valid_hex(&originals, 64)
                {
                    return Err(damaged());
                }
                released.host = None;
                released.install_index = Some(originals);
                if data.is_empty() {
                    return Ok(Replay::Complete(Box::new(released), dispatch));
                }
                delivered = Some(released);
                continue;
            }
            if let Record::Withheld {
                elapsed_us,
                issues,
                digest,
            } = record
                && !issues.is_empty()
                && data.is_empty()
            {
                add_issues(&mut released, elapsed_us, issues)?;
                if data.receipt_digest("bolt.withheld/1", &released)? == digest {
                    return Ok(Replay::Complete(Box::new(released), dispatch));
                }
            }
            return Err(damaged());
        }
        match record {
            Record::Start {
                task: name,
                guard,
                binding: key,
                base,
            } if seq == 1 && task == name && valid_hex(&key, 64) && valid_hex(&base, 64) => {
                managed_root = guard;
                revisions.insert(base.clone());
                binding = Some(key);
                original = Some(base.clone());
                current = base;
            }
            Record::Launcher { lease }
                if seq == 2 && binding.is_some() && effects.insert(lease.effect.clone()) =>
            {
                holds.open(lease)?;
            }
            Record::Retired { effect } if prepared.is_none() => {
                holds.close(&effect, dispatch.as_ref())?;
            }
            Record::Intent {
                engine,
                effect,
                revision,
                operation,
                request,
                reservation,
            } if binding.is_some()
                && current == revision
                && pending.is_none()
                && prepared.is_none()
                && valid_hex(&request, 64)
                && valid_hex(&effect, 32)
                && matches!(
                    operation.as_str(),
                    "codex"
                        | "chatgpt"
                        | "bedrock"
                        | "local"
                        | "guest"
                        | "guest_group"
                        | "mcp"
                        | "host"
                        | "sandbox"
                )
                && effects.insert(effect.clone()) =>
            {
                holds.intent(&operation, &effect, &revision, engine.as_deref())?;
                if let Some(reservation) = reservation {
                    if operation != "bedrock" {
                        return Err(damaged());
                    }
                    lines.push(meter::Line {
                        effect: effect.clone(),
                        reservation,
                        observed: None,
                    });
                }
                if operation == "guest_group" {
                    if guest_attempts.contains_key(&revision)
                        || guest_groups.insert(revision, request.clone()).is_some()
                    {
                        return Err(damaged());
                    }
                } else if operation == "guest" {
                    if guest_groups.contains_key(&revision) {
                        return Err(damaged());
                    }
                    let attempts = guest_attempts.entry(revision).or_default();
                    if attempts.len() >= 4 || attempts.contains(&request) {
                        return Err(damaged());
                    }
                    attempts.push(request.clone());
                } else if operation == "sandbox" {
                    sandbox_runs.push((effect.clone(), request.clone()));
                } else if operation == "host" {
                    host_effects.push(effect.clone());
                } else if operation == "mcp" {
                    if mcp_intent
                        .replace((effect.clone(), revision, request.clone()))
                        .is_some()
                    {
                        return Err(damaged());
                    }
                } else if operation == "bedrock" {
                    bedrock_attempts += 1;
                } else if operation == "chatgpt" {
                    chatgpt_attempts += 1;
                } else if operation == "local" {
                    local_attempts += 1;
                } else {
                    codex_attempts += 1;
                }
                if tokens::provider(&operation) {
                    model_effects.push(effect.clone());
                }
                dispatch = Some(Dispatch {
                    operation,
                    request,
                    engine,
                });
                pending = Some(effect)
            }
            Record::GuestMember {
                effect,
                index,
                request,
                revision,
            } if pending.as_ref() == Some(&effect)
                && prepared.is_none()
                && current == revision
                && guest_groups.contains_key(&revision)
                && dispatch
                    .as_ref()
                    .is_some_and(|d| d.operation == "guest_group")
                && valid_hex(&request, 64) =>
            {
                let attempts = guest_attempts.entry(revision.clone()).or_default();
                if orders.member(&revision, attempts.len()) != Some(index)
                    || attempts.contains(&request)
                {
                    return Err(damaged());
                }
                attempts.push(request);
            }
            Record::Settled {
                effect,
                outcome,
                estimate,
            } if prepared.is_none() && pending.as_ref() == Some(&effect) && !outcome.is_empty() => {
                if let Some(line) = lines.last_mut().filter(|l| l.effect == effect) {
                    if estimate.is_none() {
                        return Err(damaged());
                    }
                    line.observed = estimate;
                } else if estimate.is_some() {
                    return Err(damaged());
                }
                dispatch = None;
                pending = None
            }
            Record::Revision { revision, patch }
                if binding.is_some()
                    && pending.is_none()
                    && prepared.is_none()
                    && revisions.insert(revision.clone())
                    && !patch.is_empty()
                    && valid_hex(&revision, 64) =>
            {
                orders.advance(&current, &revision);
                first_revision.get_or_insert_with(|| revision.clone());
                current = revision;
                candidate = Some(patch);
                edits += 1;
            }
            Record::Check {
                revision,
                evidence,
                host_rejection,
                stopped_after,
                retry_test,
            } if binding.is_some()
                && !(host_rejection && stopped_after.is_some())
                && pending.is_none()
                && prepared.is_none()
                && revision == current
                && valid_hex(&evidence, 64) =>
            {
                orders.checked(&revision, retry_test)?;
                if checked
                    .insert(revision, (evidence, host_rejection, stopped_after))
                    .is_some()
                {
                    return Err(damaged());
                }
            }
            Record::Prepared { receipt: r }
                if prepared.is_none()
                    && ((r.intent == "recipe") == r.recipe.is_some())
                    && r.addons.as_ref().is_none_or(|a| {
                        a.valid()
                            && r.provider != "none"
                            && matches!(r.intent.as_str(), "ask" | "fix" | "run" | "chat")
                    })
                    && !r.limits.no_history
                    // A checkpoint may index a Sandboxed receipt just like a
                    // project turn. Its anchor restores no draft or permission.
                    && r.session.as_ref().is_none_or(|s| {
                        s.valid() && matches!(r.intent.as_str(), "ask" | "fix" | "run" | "chat")
                    })
                    && crate::guidance::valid(&r)
                    && managed_root == watermark::ManagedRoot::from_receipt(&r)
                    && r.pending == pending
                    && original.as_ref() == Some(&r.scope.revision)
                    && holds.valid(&r)
                    && orders.valid(&r, &guest_attempts)
                    && guest_groups.iter().all(|(revision, request)| {
                        r.limits.group_launcher
                            && r.frozen
                                .as_ref()
                                .and_then(|f| {
                                    f.ordered_group_digest(revision, r.first_test(revision))
                                })
                                .as_ref()
                                == Some(request)
                    })
                    && guest_attempts.keys().all(|revision| {
                        r.limits.group_launcher == guest_groups.contains_key(revision)
                    })
                    && guest_attempts.values().map(Vec::len).sum::<usize>()
                        + sandbox_runs.len()
                        == r.usage.guest_attempts as usize
                    && guest_attempts.iter().all(|(revision, requests)| {
                        r.frozen.as_ref().is_some_and(|f| {
                            requests.iter().enumerate().all(|(slot, request)| {
                                orders
                                    .member(revision, slot)
                                    .and_then(|i| f.guest_digest(i, revision))
                                    .as_ref()
                                    == Some(request)
                            })
                        })
                    })
                    && (!r.limits.fail_fast
                        || r.frozen.as_ref().is_some_and(|f| f.plan.members() > 1))
                    && r.frozen.as_ref().is_none_or(|f| {
                        checked.iter().all(|(rev, (_, rejected, stopped))| {
                            if *rejected {
                                f.plan.has_structure() && !guest_attempts.contains_key(rev)
                            } else if let Some(n) = stopped.map(usize::from) {
                                r.limits.fail_fast
                                    && rev != &r.scope.revision
                                    && (1..f.plan.members()).contains(&n)
                                    && guest_attempts.get(rev).map(Vec::len) == Some(n)
                            } else {
                                !f.plan.vm()
                                    || guest_attempts.get(rev).map(Vec::len)
                                        == Some(f.plan.members())
                            }
                        })
                    })
                    && (r.checker != contract::checker_id()
                        || r.usage
                            .reconciled(&r.trace, &r.provider, Some(&model_effects)))
                    && r.valid_mcp(mcp_intent.as_ref())
                    && r.host_commands.unwrap_or(0) as usize == host_effects.len()
                    && r.trace
                        .spans
                        .iter()
                        .filter(|s| s.operation == "host")
                        .map(|s| s.metrics.effect_id.as_ref())
                        .eq(host_effects.iter().map(Some))
                    && r.valid_host()
                    && r.sandbox.as_ref().map_or(&[][..], |s| s.runs.as_slice())
                        == sandbox_runs
                    && r.trace
                        .spans
                        .iter()
                        .filter(|s| s.operation == "sandbox")
                        .map(|s| s.metrics.effect_id.as_ref())
                        .eq(sandbox_runs.iter().map(|(id, _)| Some(id)))
                    && codex_attempts == r.usage.codex_invocations as usize
                    && chatgpt_attempts == r.usage.chatgpt_requests as usize
                    && (r.provider == "chatgpt" || chatgpt_attempts == 0)
                    && r.chatgpt.as_ref().is_none_or(|plan| {
                        r.provider == "chatgpt"
                            && (!plan.prefix_cache
                                || crate::provider::chatgpt::supports_prefix(&plan.model))
                            && crate::provider::chatgpt::validate(&plan.profile, &plan.model)
                                .is_ok()
                    })
                    && r.registration.as_ref().is_none_or(|registration| {
                        r.provider == "chatgpt" && registration.valid(r.usage.chatgpt_requests > 0)
                    })
                    && local_attempts == r.usage.local_requests as usize
                    && (r.provider == "local" || local_attempts == 0)
                    && (r.provider == "local") == r.local.is_some()
                    && r.local.as_ref().is_none_or(|p| p.valid())
                    && r.usage.estimates == lines
                    && r.valid_estimates()
                    && pool::valid(&r)
                    && bedrock_attempts == r.usage.api_key_calls as usize
                    && (r.provider == "bedrock" || bedrock_attempts == 0)
                    && (r.provider == "bedrock") == r.bedrock.is_some()
                    && (r.provider == "bedrock" || r.bedrock_pin.is_none())
                    && (r.provider == "bedrock") == r.limits.paid_api_limit_microusd.is_none()
                    && r.bedrock.as_ref().is_none_or(|p| p.validate().is_ok())
                    && r.usage.reported_turns as usize
                        <= codex_attempts
                            + chatgpt_attempts
                            + bedrock_attempts
                            + local_attempts
                    && checked.len() <= r.usage.checks as usize
                    && (r.provider == "codex" || codex_attempts == 0)
                    && r.task == task
                    && (r.status != Status::Verified || r.validate_regrade().is_ok())
                    && Some(r.binding()) == binding
                    && r.revision == current
                    && u64::from(edits) + u64::from(r.sandbox.as_ref().map_or(0, |s| s.edits))
                        == u64::from(r.usage.edits)
                    && candidate.as_deref().unwrap_or("") == r.patch =>
            {
                if let Some(origin) = &r.parent
                    && (!valid_hex(&origin.task, 32)
                        || origin.task == task
                        || !valid_hex(&origin.revision, 64)
                        || origin
                            .branch
                            .is_some_and(|v| v == 0 || v as usize > LIMIT / HEADER)
                        || origin
                            .prior_check
                            .as_ref()
                            .is_some_and(|v| !valid_hex(v, 64))
                        || first_revision
                            .as_ref()
                            .is_some_and(|id| *id != origin.revision)
                        || (first_revision.is_none()
                            && matches!(r.status, Status::Verified | Status::Answered)))
                {
                    return Err(damaged());
                }
                for e in [r.before.as_ref(), r.restored.as_deref(), r.after.as_ref()]
                    .into_iter()
                    .flatten()
                {
                    if !orders.consistent(&r, e)
                        || checked.get(&e.revision)
                            != Some(&(
                                hash_json("bolt.evidence/1", e),
                                e.host_rejection,
                                e.stopped_after,
                            ))
                    {
                        return Err(damaged());
                    }
                    if (e.host_rejection || e.stopped_after.is_some())
                        && !r.frozen.as_ref().is_some_and(|f| {
                            let base = e.revision == r.scope.revision;
                            f.grade(e, &e.revision, base, r.before.as_ref())
                                .is_ok_and(|g| !g.failures.is_empty())
                        })
                    {
                        return Err(damaged());
                    }
                }
                prepared = Some(*r);
            }
            Record::Delivery {
                elapsed_us,
                issues,
                digest,
            } if prepared.is_some() => {
                let mut r = prepared.take().unwrap();
                add_issues(&mut r, elapsed_us, issues)?;
                if data.receipt_digest("bolt.delivery/1", &r)? != digest {
                    return Err(damaged());
                }
                if data.is_empty() {
                    return Ok(Replay::Complete(Box::new(r), dispatch));
                }
                delivered = Some(r);
            }
            _ => return Err(damaged()),
        }
    }
    if seq == 0 || !data.is_empty() {
        return Err(damaged());
    }
    Ok(Replay::Prefix {
        pending,
        launcher: holds.held().map(|l| l.effect.clone()),
        torn: false,
    })
}

#[cfg(test)]
mod project_journals {
    use super::*;
    use crate::source::{Approval, directory_id};
    use std::{fs, path::Path, time::Instant};

    fn fixture(root: &Path, count: usize, nested: bool, width: usize) -> (Receipt, Original) {
        let project = root.join("project");
        fs::create_dir(&project).unwrap();
        for i in 0..count {
            let mut body = format!("VALUE = {i}\n# fixture-source-stays-private");
            body.push_str(&".".repeat(width - body.len() - 1));
            body.push('\n');
            let folder = if nested {
                let folder = project.join(format!(
                    "packages/product_{:03}/services/checkout/src/handlers",
                    i / 128
                ));
                if i.is_multiple_of(128) {
                    fs::create_dir_all(&folder).unwrap();
                }
                folder
            } else {
                project.clone()
            };
            fs::write(folder.join(format!("item.{i:05}.py")), &body).unwrap();
        }
        let mut grant = Approval::default();
        grant.add("scope", ".").unwrap();
        let (project, dir) = crate::source::root(&project).unwrap();
        let id = directory_id(&dir).unwrap();
        let (scope, original) = Scope::seal_at(&project, &grant, Some((&project, &id))).unwrap();
        assert!(scope.inventory.project);
        assert_eq!(scope.entries.len(), count);
        let receipt = Receipt {
            host: Some(false),
            install_identity: None,
            install_index: None,
            host_commands: None,
            sandbox: None,
            addons: None,
            pins: vec![],
            follow: None,
            session: None,
            recipe: None,
            task: super::id().unwrap(),
            parent: None,
            goal_digest: "1".repeat(64),
            intent: "chat".into(),
            explain_change: false,
            provider: "none".into(),
            chatgpt: None,
            registration: None,
            bedrock: None,
            bedrock_pin: None,
            local: None,
            checker: contract::checker_id(),
            revision: scope.revision.clone(),
            scope: scope.into(),
            frozen: None,
            started_ms: wall_ms(),
            elapsed_us: 0,
            limits: Limits::new(300, 1024),
            patch: String::new(),
            before: None,
            after: None,
            first_tests: Default::default(),
            restored: None,
            usage: Usage::default(),
            trace: Trace::new(),
            status: Status::Partial,
            problems: vec![],
            answer: String::new(),
            refs: vec![],
            pending: None,
            launcher: None,
            lookups: vec![],
        };
        (receipt, original)
    }

    fn replay(mut bytes: &[u8], task: &str) -> Result<Replay> {
        let len = bytes.len();
        validate_frames(task, Frames::new(&mut bytes, len), &mut |_| {})
    }

    // Recompute physical checksums to test semantic validation independently.
    fn reframe(bodies: &[&[u8]]) -> Vec<u8> {
        let mut prev = [0; 32];
        let mut journal = vec![];
        for (i, body) in bodies.iter().enumerate() {
            let mut frame = MAGIC.to_vec();
            frame.extend_from_slice(&(i as u32 + 1).to_le_bytes());
            frame.extend_from_slice(&(body.len() as u32).to_le_bytes());
            frame.extend_from_slice(&prev);
            frame.extend_from_slice(body);
            frame.extend_from_slice(&crc32fast::hash(&frame).to_le_bytes());
            prev = chain(&frame);
            journal.extend(frame);
        }
        journal
    }

    #[test]
    fn surviving_backup_name_blocks_live_delivery_and_replay() {
        let temp = tempfile::tempdir().unwrap();
        let (mut r, _) = fixture(temp.path(), 1, false, 64);
        r.patch = "private fixture".into();
        let state = temp.path().join("state");
        let store = Store::open(Some(&state), Some(&r.scope.root), true).unwrap();
        let mut observed = r.clone();
        store.observe_install(&mut observed);
        assert!(!observed.outstanding());
        let dir = store.create_originals(&mut r).unwrap();
        put(&dir, "kept", b"original").unwrap();
        let mut repeated = observed.clone();
        assert!(store.create_originals(&mut repeated).is_err());
        store.observe_install(&mut observed);
        assert!(observed.outstanding() && repeated.outstanding());
        assert_eq!(read_checked(&dir, "kept", 8).unwrap(), b"original");
    }

    #[test]
    fn project_access_loss_at_either_delivery_barrier_survives_replay() {
        for revoke_at in [1, 2] {
            let temp = tempfile::tempdir().unwrap();
            let (mut r, original) = fixture(temp.path(), 1, false, 64);
            let state = temp.path().join("state");
            let store = Store::open(Some(&state), Some(&r.scope.root), true).unwrap();
            let writer = store.begin(&r, false).unwrap();
            let clock = Clock::new(r.limits.clone(), Default::default());
            let mut calls = 0;
            let denied = Problem::blocked("Project access changed.");
            let journal = writer
                .commit(&mut r, &clock, &store, &original, || {
                    calls += 1;
                    if calls == revoke_at {
                        Err(denied.clone())
                    } else {
                        Ok(())
                    }
                })
                .unwrap();
            assert_eq!(calls, 2);
            assert_eq!(r.problems, vec![denied]);
            assert_eq!(r.status, Status::Blocked);
            assert!(!r.installable());
            drop(journal);
            assert_eq!(store.read(&r.task).unwrap(), r);
        }
    }

    #[test]
    fn delivery_holds_the_journal_through_the_publication_window() {
        let temp = tempfile::tempdir().unwrap();
        let (mut r, original) = fixture(temp.path(), 1, false, 64);
        let state = temp.path().join("state");
        let store = Store::open(Some(&state), Some(&r.scope.root), true).unwrap();
        let writer = store.begin(&r, false).unwrap();
        let clock = Clock::new(r.limits.clone(), Default::default());
        let locked = writer
            .commit(&mut r, &clock, &store, &original, || Ok(()))
            .unwrap();
        assert_eq!(store.read(&r.task).unwrap_err().status, Status::Unresolved);
        put(&store.dir, &format!("{}.install", r.task), b"").unwrap();
        drop(locked);
        let recovered = store.read(&r.task).unwrap();
        assert!(recovered.host.is_none() && recovered.outstanding());
        assert_eq!(recovered.status, Status::Unresolved);
        assert_eq!(recovered.unresolved_effects(), [r.task.as_str()]);
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn two_swaps_must_still_be_the_staged_files_at_installation_seal() {
        let temp = tempfile::tempdir().unwrap();
        let (r, original) = fixture(temp.path(), 2, false, 64);
        let mut candidate = (*original).clone();
        let mut staged = std::collections::BTreeMap::new();
        for path in original.keys() {
            let replacement: std::sync::Arc<str> = format!("{}# saved\n", original[path]).into();
            crate::source::can_install(&r.scope, path).unwrap();
            let identity =
                crate::source::install(&r.scope, path, &original[path], &replacement, || Ok(()))
                    .unwrap();
            staged.insert(path.as_str(), identity);
            candidate.insert(path.clone(), replacement);
        }
        let revision = r.scope.version(&candidate).unwrap();
        assert!(r.scope.observe_postimage(&revision, Some(&staged)).is_ok());
        let path = "item.00000.py";
        let new = r.scope.root.join("other");
        let previous = r.scope.root.join(path);
        fs::copy(&previous, &new).unwrap();
        fs::rename(&new, &previous).unwrap();
        assert!(r.scope.postimage(&revision).is_ok());
        assert!(r.scope.observe_postimage(&revision, Some(&staged)).is_err());
    }

    #[test]
    fn paged_project_replays_legacy_and_rejects_wrong_missing_or_torn_pages() {
        let temp = tempfile::tempdir().unwrap();
        let (mut r, original) = fixture(temp.path(), 513, true, 64);
        let state = temp.path().join("state");
        let store = Store::open(Some(&state), Some(&r.scope.root), true).unwrap();
        let journal = store.begin(&r, false).unwrap();
        let clock = Clock::new(r.limits.clone(), Default::default());
        journal
            .commit(&mut r, &clock, &store, &original, || Ok(()))
            .unwrap();
        assert!(r.problems.is_empty(), "{:?}", r.problems);
        assert_eq!(store.read(&r.task).unwrap(), r);
        let mut public = r.public();
        assert_eq!(
            public["scope"].as_array().unwrap().len(),
            r.scope.entries.len()
        );
        public["scope"] = json!([]);
        assert_eq!(public, r.public_view(false));
        let mut logical = 0;
        store
            .read_records(&r.task, |_| logical += 1)
            .unwrap()
            .complete()
            .unwrap();
        assert_eq!(logical, 3);
        let path = state.join(format!("{}.nymcode", r.task));
        let bytes = fs::read(path).unwrap();
        assert!(!String::from_utf8_lossy(&bytes).contains("fixture-source-stays-private"));
        let mut frames = Frames::new(&bytes[..], bytes.len());
        let mut prev = [0; 32];
        let mut parts = vec![];
        while !frames.is_empty() {
            let frame = frames.next().unwrap();
            let body = frames::decode(frame, parts.len() as u32 + 1, &prev).unwrap();
            parts.push(body.to_vec());
            prev = chain(frame);
        }
        let parts = parts.iter().map(Vec::as_slice).collect::<Vec<_>>();
        assert_eq!(parts.len(), 8);
        assert_eq!(reframe(&parts), bytes);
        assert!(
            parts[1..6]
                .iter()
                .all(|p| p.starts_with(br#"{"event":"project_page""#))
        );
        assert_eq!(
            frames::receipt_digest("bolt.delivery/1", &r).unwrap(),
            hash_json("bolt.delivery/1", &r)
        );
        let inline = serde_json::to_vec(&JournalRecord::Prepared { receipt: &r }).unwrap();
        let old = reframe(&[parts[0], &inline, parts[7]]);
        assert_eq!(replay(&old, &r.task).unwrap().complete().unwrap().0, r);

        let rejects = |p: &[&[u8]]| {
            let bytes = reframe(p);
            assert!(replay(&bytes, &r.task).is_err());
            assert!(
                replay_frames(
                    &r.task,
                    Frames::new(&mut &bytes[..], bytes.len()),
                    &mut |_| {},
                    frames::ProjectPages::checking(&r.scope),
                )
                .is_err()
            );
        };
        rejects(&[parts[0], parts[6], parts[7]]);
        let mut wrong = parts.clone();
        wrong.swap(2, 3);
        rejects(&wrong);
        wrong = parts.clone();
        wrong.remove(5); // Missing last page.
        rejects(&wrong);
        wrong = parts.clone();
        wrong[2] = wrong[1];
        rejects(&wrong);
        wrong = parts.clone();
        wrong[6] = &inline; // Inline and paged copies cannot coexist.
        rejects(&wrong);
        let mut alias = frames::prepared(&r).into_owned();
        std::sync::Arc::get_mut(&mut alias.scope)
            .unwrap()
            .root
            .push("");
        let aliased_header =
            serde_json::to_vec(&JournalRecord::Prepared { receipt: &alias }).unwrap();
        wrong[6] = &aliased_header;
        rejects(&wrong);
        wrong = parts.clone();
        wrong.push(parts[1]); // No metadata after a delivery.
        rejects(&wrong);
        let changed = String::from_utf8(parts[4].to_owned()).unwrap().replacen(
            r#""writable":true"#,
            r#""writable":false"#,
            1,
        );
        assert_ne!(changed.as_bytes(), parts[4]);
        wrong = parts.clone();
        wrong[4] = changed.as_bytes();
        rejects(&wrong);
        let prefix = reframe(&parts[..3]);
        assert!(matches!(
            replay(&prefix, &r.task),
            Ok(Replay::Prefix { torn: false, .. })
        ));
        assert!(matches!(
            replay(&prefix[..prefix.len() - 3], &r.task),
            Ok(Replay::Prefix { torn: true, .. })
        ));
        let effect = "c".repeat(32);
        let intent = serde_json::to_vec(&Record::Intent {
            effect: effect.clone(),
            operation: "local".into(),
            revision: r.revision.clone(),
            request: "d".repeat(64),
            engine: None,
            reservation: None,
        })
        .unwrap();
        let mut pending = parts[..6].to_vec();
        pending.push(&intent);
        pending.push(parts[6]);
        let interrupted = reframe(&pending);
        assert!(matches!(
            replay(&interrupted[..interrupted.len() - 1], &r.task),
            Ok(Replay::Prefix { pending: Some(id), torn: true, .. }) if id == effect
        ));
        // The first effect may not split the metadata or precede a page.
        pending.swap(1, 6);
        rejects(&pending);
        let mut corrupt = prefix;
        let last = corrupt.len() - 1;
        corrupt[last] ^= 1;
        assert!(replay(&corrupt, &r.task).is_err());
    }

    #[test]
    fn oversize_project_is_rejected_before_start_or_dispatch() {
        let temp = tempfile::tempdir().unwrap();
        let (mut r, _) = fixture(temp.path(), 1, false, 64);
        let state = temp.path().join("state");
        let store = Store::open(Some(&state), Some(&r.scope.root), true).unwrap();
        let scope = std::sync::Arc::get_mut(&mut r.scope).unwrap();
        let (_, entry) = scope.entries.pop_first().unwrap();
        let stem = "x".repeat(216);
        for i in 0..6600 {
            let mut e = entry.clone();
            e.manifest.path = format!("{stem}_{i}.py");
            scope.entries.insert(e.manifest.path.clone(), e);
        }
        let error = store.begin(&r, false).err().unwrap();
        assert_eq!(error.status, Status::Exhausted);
        assert!(!state.join(format!("{}.nymcode", r.task)).exists());
    }

    fn pss_kib() -> Option<usize> {
        if !cfg!(target_os = "linux") {
            return None;
        }
        fs::read_to_string("/proc/self/smaps_rollup")
            .ok()?
            .lines()
            .find(|line| line.starts_with("Pss:"))?
            .split_ascii_whitespace()
            .nth(1)?
            .parse()
            .ok()
    }

    fn roundtrip(nested: bool) {
        let temp = tempfile::tempdir().unwrap();
        let before = pss_kib();
        let (mut r, original) = fixture(temp.path(), 8192, nested, 2048);
        let state = temp.path().join("state");
        let store = Store::open(Some(&state), Some(&r.scope.root), true).unwrap();
        let clock = Clock::new(r.limits.clone(), Default::default());
        let sealed = pss_kib();
        let start = Instant::now();
        let writer = store.begin(&r, true).unwrap();
        let opened = start.elapsed();
        let after_open = pss_kib();
        r.usage.decisions = 32;
        writer.admit_decision(&r).unwrap();
        r.usage.decisions = 0;
        let commit = Instant::now();
        writer
            .commit(&mut r, &clock, &store, &original, || Ok(()))
            .unwrap();
        let delivered = commit.elapsed();
        let after_commit = pss_kib();
        assert!(r.problems.is_empty(), "{:?}", r.problems);
        let load = Instant::now();
        let loaded = store.read(&r.task).unwrap();
        let read = load.elapsed();
        assert_eq!(loaded, r);
        let after_load = pss_kib();
        eprintln!(
            "PSS KiB before={before:?} sealed={sealed:?} opened={after_open:?} committed={after_commit:?} loaded={after_load:?}"
        );
        let bytes = fs::metadata(state.join(format!("{}.nymcode", r.task)))
            .unwrap()
            .len();
        assert!(bytes <= LIMIT as u64);
        eprintln!(
            "nested={nested} files=8192 source_bytes=16777216 journal_bytes={bytes} begin={opened:?} commit={delivered:?} read={read:?}"
        );
        #[cfg(target_os = "linux")]
        if let Ok(status) = fs::read_to_string("/proc/self/status")
            && let Some(peak) = status.lines().find(|line| line.starts_with("VmHWM:"))
        {
            eprintln!("Test process peak including the live project and fixture setup {peak}");
        }
    }

    #[test]
    #[ignore = "16 MiB / 8192-file project, run separately for memory timing"]
    fn roundtrip_flat_project() {
        roundtrip(false);
    }

    #[test]
    #[ignore = "16 MiB / 8192-file project, run separately for memory timing"]
    fn roundtrip_nested_project() {
        roundtrip(true);
    }
}

//! Single-writer private journals. A missing, short or contradictory record
//! cannot yield an accepted patch. There is no automatic redispatch on replay.
use crate::{
    checker::{Language, Phase},
    edits::Route,
    problem::{Problem, Result, digest, valid_hex},
    receipt::{Candidate, Receipt, Review},
    source::{Manifest, component_ok, excludes, read_checked, root},
};
use cap_fs_ext::{DirExt, FollowSymlinks, OpenOptionsFollowExt};
use cap_std::fs::{Dir, DirBuilder, File, OpenOptions};
use serde::{Deserialize, Serialize};
use std::{
    env,
    io::Write,
    path::{Component, Path, PathBuf},
};

const LIMIT: usize = 192 * 1024;
const FRAME_LIMIT: usize = 96 * 1024;
const HEADER: usize = 4 + 4 + 4 + 32;
const MAGIC: &[u8; 4] = b"BH1\0";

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
        .join("bolt-v5"))
}

fn sync_dir(dir: &Dir) -> Result<()> {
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

fn fresh(path: &Path, source: Option<&Path>) -> Result<Dir> {
    let path = destination(path)?;
    let (location, parent) = root(path.parent().unwrap())?;
    excludes(source, &location, &parent)?;
    let name = path
        .file_name()
        .unwrap()
        .to_str()
        .ok_or_else(|| Problem::blocked("Unsupported directory name."))?;
    create_directory(&parent, name)
}

fn create_file(dir: &Dir, name: &str) -> Result<File> {
    if !component_ok(name) {
        return Err(Problem::blocked("Invalid storage file name."));
    }
    let mut opts = OpenOptions::new();
    opts.write(true).create_new(true).follow(FollowSymlinks::No);
    #[cfg(unix)]
    cap_std::fs::OpenOptionsExt::mode(&mut opts, 0o600);
    dir.open_with(name, &opts)
        .map_err(|e| Problem::io("Cannot create a new private file", e))
}

fn put(dir: &Dir, name: &str, data: &[u8]) -> Result<()> {
    let mut f = create_file(dir, name)?;
    f.write_all(data)
        .and_then(|_| f.sync_all())
        .map_err(|e| Problem::io("Failed to persist a private artifact", e))?;
    sync_dir(dir)
}

pub fn fixture(out: &Path, language: Language) -> Result<()> {
    let dir = fresh(out, None)?;
    put(&dir, language.file(), language.source().as_bytes())?;
    put(&dir, "correct.patch", language.correct_patch().as_bytes())?;
    put(&dir, "clear-all.patch", language.wrong_patch().as_bytes())?;
    put(
        &dir,
        "both-removed.patch",
        language.both_removed_patch().as_bytes(),
    )?;
    Ok(())
}
pub fn export(out: &Path, receipt: &Receipt, review: Option<&Review>) -> Result<()> {
    receipt.current(crate::runtime::wall_ms())?;
    if receipt.status != crate::problem::Status::Verified {
        return Err(Problem::blocked(
            "Only a currently verified private patch is exportable in this preview.",
        ));
    }
    let candidate = receipt
        .candidate
        .as_ref()
        .ok_or_else(|| Problem::partial("Missing private patch."))?;
    let dir = fresh(out, receipt.base.root.as_deref())?;
    let base = serde_json::to_vec_pretty(&receipt.base.manifest).unwrap();
    let proof = serde_json::to_vec_pretty(&receipt.public(review)).unwrap();
    put(&dir, "change.patch", candidate.patch.as_bytes())?;
    put(&dir, "base.json", &base)?;
    put(&dir, "receipt.json", &proof)?;
    receipt.current(crate::runtime::wall_ms())?;
    let mark = digest(
        "bolt.export/1",
        &[candidate.patch.as_bytes(), &base, &proof],
    );
    put(&dir, "COMPLETE", mark.as_bytes())
}

pub struct Store {
    dir: Dir,
}
impl Store {
    pub fn open(location: Option<&Path>, source: Option<&Path>, create: bool) -> Result<Self> {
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
        Ok(Self { dir })
    }
    pub fn journal(&self, receipt: &Receipt) -> Result<Journal> {
        if !valid_hex(&receipt.task, 32) {
            return Err(Problem::blocked("Invalid task ID."));
        }
        let f = create_file(&self.dir, &format!("{}.bolt", receipt.task))?;
        let mut journal = Journal {
            file: f,
            seq: 0,
            previous: [0; 32],
            written: 0,
        };
        journal.append(&Record::Started {
            task: receipt.task.clone(),
            base: receipt.base.manifest.clone(),
            route: receipt.route,
            contract: receipt.contract.clone(),
        })?;
        sync_dir(&self.dir)?;
        Ok(journal)
    }
    pub fn load(&self, task: &str) -> Result<Receipt> {
        self.read(task, ReadView::Delivered)
    }
    fn read(&self, task: &str, view: ReadView) -> Result<Receipt> {
        if !valid_hex(task, 32) {
            return Err(Problem::blocked("Use the full 32-character task ID."));
        }
        let data = read_checked(&self.dir, &format!("{task}.bolt"), LIMIT).map_err(|_| {
            Problem::recovery("The task journal is unavailable or cannot be opened safely.")
        })?;
        replay(task, &data, view)
    }
    pub fn review(&self, receipt: &Receipt) -> Result<Option<Review>> {
        let file = format!("{}.review", receipt.task);
        if matches!(self.dir.symlink_metadata(&file),Err(e) if e.kind()==std::io::ErrorKind::NotFound)
        {
            return Ok(None);
        }
        let data = read_checked(&self.dir, &file, 2048)?;
        let frame = decode_frame(&data, 1, &[0; 32])?;
        let feedback: Review = serde_json::from_slice(frame.body).map_err(|_| damaged())?;
        if frame.end != data.len()
            || feedback.task != receipt.task
            || Some(feedback.revision.as_str()) != receipt.candidate_id()
        {
            return Err(damaged());
        }
        Ok(Some(feedback))
    }
    pub fn record_review(&self, receipt: &Receipt, decision: Review) -> Result<()> {
        receipt.current(crate::runtime::wall_ms())?;
        if Some(decision.revision.as_str()) != receipt.candidate_id()
            || decision.task != receipt.task
        {
            return Err(Problem::stale(
                "The feedback must identify the exact displayed candidate revision.",
            ));
        }
        let bytes = encode_frame(&decision, 1, &[0; 32])?;
        put(&self.dir, &format!("{}.review", receipt.task), &bytes)
    }
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Record {
    Started {
        task: String,
        base: Manifest,
        route: Route,
        contract: String,
    },
    Intent {
        effect: String,
        phase: Phase,
        revision: String,
    },
    Settled {
        effect: String,
        observation_digest: Option<String>,
    },
    Sealed {
        candidate: Candidate,
    },
    Prepared {
        receipt: Box<Receipt>,
    },
    Delivery {
        reasons: Vec<Problem>,
        elapsed_us: u64,
    },
}
pub struct Journal {
    file: File,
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

fn encode_frame(record: &impl Serialize, seq: u32, previous: &[u8; 32]) -> Result<Vec<u8>> {
    let payload = serde_json::to_vec(record).map_err(|_| damaged())?;
    if payload.len() > FRAME_LIMIT {
        return Err(Problem::exhausted("Journal frame exceeds its quota."));
    }
    let mut frame = Vec::with_capacity(HEADER + payload.len() + 4);
    frame.extend_from_slice(MAGIC);
    frame.extend_from_slice(&seq.to_le_bytes());
    frame.extend_from_slice(&(payload.len() as u32).to_le_bytes());
    frame.extend_from_slice(previous);
    frame.extend_from_slice(&payload);
    frame.extend_from_slice(&crc32fast::hash(&frame).to_le_bytes());
    Ok(frame)
}
struct Frame<'a> {
    body: &'a [u8],
    end: usize,
}
fn decode_frame<'a>(data: &'a [u8], seq: u32, previous: &[u8; 32]) -> Result<Frame<'a>> {
    if data.len() < HEADER + 4
        || &data[..4] != MAGIC
        || data[4..8] != seq.to_le_bytes()
        || data[12..HEADER] != *previous
    {
        return Err(damaged());
    }
    let size = u32::from_le_bytes(data[8..12].try_into().unwrap()) as usize;
    let end = HEADER + size;
    if size > FRAME_LIMIT
        || end + 4 > data.len()
        || crc32fast::hash(&data[..end]).to_le_bytes() != data[end..end + 4]
    {
        return Err(damaged());
    }
    Ok(Frame {
        body: &data[HEADER..end],
        end: end + 4,
    })
}
impl Journal {
    /// A prepared receipt is private to this writer. Public readers always
    /// require the following delivery record, even on an exact frame boundary.
    pub fn prepare(&mut self, store: &Store, receipt: &Receipt) -> Result<Receipt> {
        self.append(&Record::Prepared {
            receipt: Box::new(receipt.clone()),
        })?;
        let saved = store.read(&receipt.task, ReadView::Prepared)?;
        if saved != *receipt {
            return Err(Problem::recovery(
                "Durable receipt replay did not match the completed task.",
            ));
        }
        Ok(saved)
    }
    pub fn append(&mut self, record: &Record) -> Result<()> {
        let frame = encode_frame(record, self.seq + 1, &self.previous)?;
        if self.written + frame.len() > LIMIT || self.seq >= 12 {
            return Err(Problem::exhausted("The task journal reached its quota."));
        }
        self.file
            .write_all(&frame)
            .and_then(|_| self.file.sync_all())
            .map_err(|_| {
                Problem::recovery("A required journal write or sync failed. Dispatch stopped.")
            })?;
        self.seq += 1;
        self.previous = chain(&frame);
        self.written += frame.len();
        Ok(())
    }
}

enum ReadView {
    Prepared,
    Delivered,
}

fn replay(task: &str, mut data: &[u8], view: ReadView) -> Result<Receipt> {
    let mut previous = [0; 32];
    let mut seq = 0;
    let mut start = None;
    let mut pending = None;
    let mut sealed = None;
    let mut seen = vec![];
    let mut observations = [None, None];
    while !data.is_empty() {
        seq += 1;
        if seq > 12 {
            return Err(damaged());
        }
        let frame = decode_frame(data, seq, &previous)?;
        let record: Record = serde_json::from_slice(frame.body).map_err(|_| damaged())?;
        previous = chain(&data[..frame.end]);
        data = &data[frame.end..];
        match record {
            Record::Started {
                task: t,
                base,
                route,
                contract,
            } if t == task && seq == 1 => start = Some((base, route, contract)),
            Record::Sealed { candidate }
                if pending.is_none() && sealed.is_none() && observations[0].is_some() =>
            {
                sealed = Some(candidate)
            }
            Record::Intent {
                effect,
                phase,
                revision,
            } if pending.is_none() && valid_hex(&effect, 32) && !seen.contains(&effect) => {
                let expected = match phase {
                    Phase::Baseline if seen.is_empty() => {
                        start.as_ref().map(|(base, _, _)| &base.revision)
                    }
                    Phase::Candidate if seen.len() == 1 => {
                        sealed.as_ref().map(|c| &c.manifest.revision)
                    }
                    _ => None,
                };
                if expected != Some(&revision) {
                    return Err(damaged());
                }
                seen.push(effect.clone());
                pending = Some(effect)
            }
            Record::Settled {
                effect,
                observation_digest,
            } if pending.as_ref() == Some(&effect) => {
                observations[seen.len() - 1] = observation_digest;
                pending = None;
            }
            Record::Prepared { receipt: mut r } => {
                let (base, route, contract) = start.ok_or_else(damaged)?;
                if r.base.manifest != base
                    || r.task != task
                    || r.route != route
                    || r.contract != contract
                    || r.unresolved_effects != pending.into_iter().collect::<Vec<_>>()
                    || r.candidate != sealed
                    || r.usage.guest_attempts as usize != seen.len()
                    || observations[0].as_ref() != r.before.as_ref().map(|e| &e.observation_digest)
                    || observations[1].as_ref() != r.after.as_ref().map(|e| &e.observation_digest)
                {
                    return Err(damaged());
                }
                if matches!(view, ReadView::Prepared) {
                    return if data.is_empty() {
                        Ok(*r)
                    } else {
                        Err(damaged())
                    };
                }
                if data.is_empty() {
                    return Err(Problem::recovery(
                        "Missing delivery decision. No result can be verified or exported.",
                    ));
                }
                if seq >= 12 {
                    return Err(damaged());
                }
                let last = decode_frame(data, seq + 1, &previous)?;
                if last.end != data.len() {
                    return Err(damaged());
                }
                let Record::Delivery {
                    reasons,
                    elapsed_us,
                } = serde_json::from_slice(last.body).map_err(|_| damaged())?
                else {
                    return Err(damaged());
                };
                r.deliver(&reasons, elapsed_us)?;
                return Ok(*r);
            }
            _ => return Err(damaged()),
        }
    }
    if let Some(effect) = pending {
        return Err(Problem::recovery(format!(
            "Missing final receipt. Guest effect {effect} is unresolved. No operation was replayed."
        )));
    }
    Err(Problem::recovery(
        "Missing final receipt. The outcome is unknown. No operation was replayed.",
    ))
}

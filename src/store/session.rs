//! Optional session checkpoints. Each entry is a task locator plus the
//! original task binding. The only open turn can be the last one. Before
//! appending another, replay its task journal under current authority.
//! Storing this list never copies a prompt, a grant or a provider continuation.
use super::*;
use crate::{policy::Right, source, ui::Ui};
use cap_fs_ext::MetadataExt;
use sha2::{Digest, Sha256};
use std::io::{Read, Seek};

const MAGIC: &[u8; 4] = b"BHS1";
const HEADER: usize = 4 + 4 + 32 + 32;
const ENTRY: usize = 16 + 32;
const MAX: u32 = 10_000;
const LIMIT: usize = HEADER + ENTRY * MAX as usize;
const PAGE: u32 = 12;
const PREFIX: &str = "session-";

fn fail() -> Problem {
    Problem::recovery(
        "Session checkpoint is incomplete or inconsistent. Inspect individual tasks with nymcode tasks and nymcode recover. No retry.",
    )
}

fn file_name(id: &str) -> Result<String> {
    if !valid_hex(id, 32) {
        return Err(Problem::blocked(
            "Use a complete session ID. Create one with nymcode session new.",
        ));
    }
    Ok(format!("{PREFIX}{id}.bin"))
}

fn context(id: &str, project: &Path, limits: &Limits, write: bool) -> Result<[u8; 32]> {
    let rights: &[_] = if write {
        &[Right::Read, Right::Retain]
    } else {
        &[Right::Read]
    };
    limits.permit(Some(project), rights)?;
    let (path, dir) = root(project)?;
    let meta = dir.dir_metadata().map_err(|_| fail())?;
    context_for(id, &path, &meta, limits)
}

// Bind the whole page to the directory opened before enumeration. Resolving
// the pathname afresh for each row could mix two projects during a rename.
fn context_for(
    id: &str,
    path: &Path,
    meta: &cap_std::fs::Metadata,
    limits: &Limits,
) -> Result<[u8; 32]> {
    let binding = hash_json(
        "bolt.session-context/1",
        &(id, path, meta.dev(), meta.ino(), &limits.policy_id),
    );
    let mut digest = [0; 32];
    hex::decode_to_slice(binding, &mut digest).map_err(|_| fail())?;
    Ok(digest)
}

// Bind the task to the exact predecessor list as well as linking the list
// to the task. A valid task copied from a different session cannot advance it.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Anchor {
    pub id: String,
    pub turn: u32,
    previous: String,
}

impl Anchor {
    pub(super) fn valid(&self) -> bool {
        valid_hex(&self.id, 32) && (1..=MAX).contains(&self.turn) && valid_hex(&self.previous, 64)
    }
    pub fn public(&self) -> Value {
        json!({"id":self.id,"turn":self.turn})
    }
}

// The checkpoint is one bounded object. Its digest covers the ordered fixed-
// width records, count, format, session ID and root/policy identity. The
// count in the header also detects deletion of a whole entry at EOF.
struct Checkpoint {
    context: [u8; 32],
    count: u32,
    hash: Sha256,
    last: Option<[u8; ENTRY]>,
    before: Option<[u8; 32]>,
    rows: Vec<(u32, String)>,
}
impl Checkpoint {
    fn empty(id: &str, context: [u8; 32]) -> Self {
        Self {
            context,
            count: 0,
            last: None,
            before: None,
            rows: Vec::new(),
            hash: Sha256::new()
                .chain_update(b"bolt.session-list/1")
                .chain_update(MAGIC)
                .chain_update(id.as_bytes())
                .chain_update(context),
        }
    }

    fn header(&self) -> [u8; HEADER] {
        let mut header = [0; HEADER];
        header[..4].copy_from_slice(MAGIC);
        header[4..8].copy_from_slice(&self.count.to_le_bytes());
        header[8..40].copy_from_slice(&self.context);
        header[40..].copy_from_slice(
            &self
                .hash
                .clone()
                .chain_update(self.count.to_le_bytes())
                .finalize(),
        );
        header
    }

    fn parse(id: &str, input: &mut impl Read, len: usize, after: Option<u32>) -> Result<Self> {
        let mut header = [0u8; HEADER];
        input.read_exact(&mut header).map_err(|_| fail())?;
        let count = u32::from_le_bytes(header[4..8].try_into().unwrap());
        if &header[..4] != MAGIC || count > MAX || len != HEADER + count as usize * ENTRY {
            return Err(fail());
        }
        let mut state = Self::empty(id, header[8..40].try_into().unwrap());
        let skip = after.unwrap_or_else(|| count.saturating_sub(PAGE));
        let mut window = [0u8; ENTRY * 256];
        while state.count < count {
            let n = (count - state.count).min(256);
            let chunk = &mut window[..n as usize * ENTRY];
            input.read_exact(chunk).map_err(|_| fail())?;
            let through = state.count + n;
            if through == count {
                let (prior, last) = chunk.split_at(chunk.len() - ENTRY);
                state.hash.update(prior);
                state.before = Some(
                    state
                        .hash
                        .clone()
                        .chain_update((count - 1).to_le_bytes())
                        .finalize()
                        .into(),
                );
                state.hash.update(last);
                state.last = Some(last.try_into().unwrap());
            } else {
                state.hash.update(&*chunk);
            }
            for turn in skip.max(state.count)..through.min(skip.saturating_add(PAGE)) {
                let offset = (turn - state.count) as usize * ENTRY;
                state
                    .rows
                    .push((turn + 1, hex::encode(&chunk[offset..offset + 16])));
            }
            state.count = through;
        }
        if state.header() != header {
            return Err(fail());
        }
        if skip > count {
            return Err(Problem::blocked(
                "The requested turn is beyond this session.",
            ));
        }
        Ok(state)
    }

    fn read(store: &Store, id: &str, after: Option<u32>) -> Result<Self> {
        source::with_journal(&store.dir, &file_name(id)?, LIMIT, |file, len| {
            Self::parse(id, file, len, after)
        })
    }

    fn matches(&self, id: &str, project: &Path, limits: &Limits, write: bool) -> Result<()> {
        self.check_context(context(id, project, limits, write)?)
    }

    fn check_context(&self, expected: [u8; 32]) -> Result<()> {
        if self.context != expected {
            return Err(Problem::blocked(
                "Session belongs to a different project identity or policy.",
            ));
        }
        Ok(())
    }

    fn latest(&self) -> Option<String> {
        self.last.map(|record| hex::encode(&record[..16]))
    }

    fn prior(
        &self,
        store: &Store,
        id: &str,
        project: &Path,
        limits: &Limits,
    ) -> Result<Option<Status>> {
        let Some(last) = self.last else {
            return Ok(None);
        };
        let task = hex::encode(&last[..16]);
        let unavailable = || {
            Problem::recovery(format!(
                "Cannot confirm session task {task}. Inspect nymcode recover {task}. No action started."
            ))
        };
        let (receipt, _) = store.load(&task).map_err(|_| unavailable())?;
        receipt.authority()?;
        let anchor = Anchor {
            id: id.into(),
            turn: self.count,
            previous: hex::encode(self.before.ok_or_else(fail)?),
        };
        if receipt.session.as_ref() != Some(&anchor)
            || receipt.scope.root != project
            || receipt.limits.policy_id != limits.policy_id
            || hex::encode(&last[16..]) != receipt.binding()
            || receipt.outstanding()
            || receipt.status == Status::Unresolved
        {
            return Err(unavailable());
        }
        Ok(Some(receipt.status))
    }

    fn add(&mut self, r: &Receipt) -> Result<[u8; ENTRY]> {
        if self.count >= MAX {
            return Err(Problem::exhausted(
                "Session reached 10,000 turns. Create a new session.",
            ));
        }
        let mut entry = [0; ENTRY];
        hex::decode_to_slice(&r.task, &mut entry[..16]).map_err(|_| fail())?;
        hex::decode_to_slice(r.binding(), &mut entry[16..]).map_err(|_| fail())?;
        self.push(entry);
        Ok(entry)
    }

    fn push(&mut self, entry: [u8; ENTRY]) {
        self.before = Some(self.header()[40..].try_into().unwrap());
        self.hash.update(entry);
        self.last = Some(entry);
        self.count += 1;
    }

    // Explicit historical replay of every attached task. Ordinary
    // navigation only needs the latest task's control state.
    fn audit(
        &self,
        store: &Store,
        id: &str,
        project: &Path,
        clock: &Clock,
    ) -> Result<Option<Status>> {
        let name = file_name(id)?;
        source::with_journal(&store.dir, &name, LIMIT, |file, len| {
            let mut input = std::io::BufReader::with_capacity(12 * 1024, file);
            let mut header = [0; HEADER];
            input.read_exact(&mut header).map_err(|_| fail())?;
            if self.header() != header || len != HEADER + self.count as usize * ENTRY {
                return Err(fail());
            }
            let mut prefix = Self::empty(id, self.context);
            let mut latest = None;
            for _ in 0..self.count {
                clock.guard()?;
                let mut entry = [0; ENTRY];
                input.read_exact(&mut entry).map_err(|_| fail())?;
                prefix.push(entry);
                latest = prefix.prior(store, id, project, &clock.limits)?;
            }
            if prefix.header() != header {
                return Err(fail());
            }
            clock.guard()?;
            Ok(latest)
        })
    }
}

pub struct Writer {
    file: File,
    id: String,
    state: Checkpoint,
}

impl Writer {
    pub fn open(store: &Store, id: &str, project: &Path, clock: &Clock) -> Result<Self> {
        let name = file_name(id)?;
        clock
            .limits
            .permit(Some(project), &[Right::Read, Right::Retain])?;
        let (pin, expected) = source::checked_leaf(&store.dir, &name, LIMIT)?;
        let mut options = OpenOptions::new();
        options.read(true).write(true).follow(FollowSymlinks::No);
        #[cfg(unix)]
        cap_std::fs::OpenOptionsExt::custom_flags(&mut options, libc::O_NONBLOCK | libc::O_NOCTTY);
        let file = store
            .dir
            .open_with(&name, &options)
            .map_err(|_| fail())?
            .into_std();
        file.try_lock()
            .map_err(|_| Problem::blocked("Session in use. Wait for the active turn to finish."))?;
        let mut file = File::from_std(file);
        let actual = file.metadata().map_err(|_| fail())?;
        if expected.dev() != actual.dev() || expected.ino() != actual.ino() {
            return Err(fail());
        }
        drop(pin);
        let state = source::with_written(
            &store.dir,
            &name,
            &mut file,
            expected.len() as usize,
            |file, len| Checkpoint::parse(id, file, len, None),
        )?;
        state.matches(id, project, &clock.limits, true)?;
        state.prior(store, id, project, &clock.limits)?;
        if state.count >= MAX {
            return Err(Problem::exhausted(
                "Session reached 10,000 turns. Create a new session.",
            ));
        }
        clock.guard()?;
        Ok(Self {
            file,
            id: id.to_owned(),
            state,
        })
    }

    pub fn anchor(&self) -> Anchor {
        Anchor {
            id: self.id.clone(),
            turn: self.state.count + 1,
            previous: hex::encode(&self.state.header()[40..]),
        }
    }

    pub fn plan(&self) -> Value {
        json!({"id":self.id,"turn":self.state.count+1,"prior":self.state.latest(),"grants_restored":0,"context_restored":false})
    }

    // Called only after the task start exists and before any effect. A short
    // write, failed sync, wrong file or invalid readback prevents dispatch.
    // On interruption any length/digest disagreement blocks future turns.
    pub fn attach(&mut self, store: &Store, r: &Receipt, clock: &Clock) -> Result<()> {
        let name = file_name(&self.id)?;
        clock.guard()?;
        self.state
            .matches(&self.id, &r.scope.root, &clock.limits, true)?;
        let size = HEADER + self.state.count as usize * ENTRY;
        let current = source::with_written(&store.dir, &name, &mut self.file, size, |f, n| {
            Checkpoint::parse(&self.id, f, n, None)
        })?;
        if current.header() != self.state.header() || r.session.as_ref() != Some(&self.anchor()) {
            return Err(fail());
        }
        let entry = self.state.add(r)?;
        let header = self.state.header();
        self.file
            .write_all(&entry)
            .and_then(|_| self.file.rewind())
            .and_then(|_| self.file.write_all(&header))
            .and_then(|_| self.file.sync_all())
            .map_err(|_| fail())?;
        let len = HEADER + self.state.count as usize * ENTRY;
        let sealed = source::with_written(&store.dir, &name, &mut self.file, len, |f, n| {
            Checkpoint::parse(&self.id, f, n, None)
        })?;
        if sealed.header() != header || sealed.last != Some(entry) {
            return Err(fail());
        }
        self.state
            .matches(&self.id, &r.scope.root, &clock.limits, true)?;
        clock.guard()
    }
}

#[derive(clap::Args)]
pub struct Command {
    /// Session ID or "new" to start an empty session.
    pub id: String,
    /// The same named project root used to create the session.
    #[arg(long, default_value = ".")]
    pub base: PathBuf,
    /// Return up to twelve references after this turn. Default is the last page.
    #[arg(long, conflicts_with = "forget")]
    pub after: Option<u32>,
    /// Replay every referenced journal in order. Never execute a tool or restore a grant.
    #[arg(long, conflicts_with = "forget")]
    pub audit: bool,
    /// Preview removal of this checkpoint only. All task journals remain.
    #[arg(long)]
    pub forget: bool,
    /// Digest from a fresh --forget preview.
    #[arg(long, requires = "forget")]
    pub confirm: Option<String>,
}

// Checkpoint timestamps select a bounded candidate window. Never publish a
// name, count or error from a checkpoint without confirming its authority.
const HISTORY_WINDOW: usize = 50;

fn verified_row(
    store: &Store,
    id: &str,
    project: &Path,
    identity: &cap_std::fs::Metadata,
    limits: &Limits,
) -> Result<(u32, Option<String>, Option<Status>)> {
    let checkpoint = Checkpoint::read(store, id, None)?;
    checkpoint.check_context(context_for(id, project, identity, limits)?)?;
    let latest = checkpoint.prior(store, id, project, limits)?;
    Ok((checkpoint.count, checkpoint.latest(), latest))
}

/// Navigation only. This never attaches to or acts on a selected session.
pub fn list(
    location: Option<&Path>,
    base: &Path,
    limit: u8,
    clock: &Clock,
    ui: &mut Ui,
    page: Option<&mut Vec<String>>,
) -> Result<Status> {
    clock.admit_controller(false)?;
    if !(1..=50).contains(&limit) {
        return Err(Problem::blocked("Select between 1 and 50 history rows."));
    }
    let (project, held) = root(base)?;
    clock.limits.permit(Some(&project), &[Right::Read])?;
    let prior = held.dir_metadata().map_err(|_| fail())?;
    let mut numbers = Vec::new();
    let mut rows = Vec::with_capacity(usize::from(limit));
    let mut incomplete = false;
    // A row is a full reference. At phone widths, leave the exact ID to
    // /session N rather than showing a clipped name that cannot be used.
    let narrow = page.is_some() && nymcode_core::terminal::size().0 < 75;
    let mut text = if narrow {
        format!(
            "Project sessions · historical results\n  From the {HISTORY_WINDOW} latest checkpoints."
        )
    } else {
        format!(
            "Sessions in this project · historical results\n  From the {HISTORY_WINDOW} most recent checkpoints in this store."
        )
    };
    if let Some(store) = Store::existing(location, Some(&project))? {
        let latest = recent::newest_sessions(&store.dir, HISTORY_WINDOW, clock)?;
        for id in latest {
            clock.guard()?;
            let Ok((turns, last, recorded)) =
                verified_row(&store, &id, &project, &prior, &clock.limits)
            else {
                // An unreadable checkpoint, a different scope and a pending
                // effect reveal no identifier or diagnostic from that row.
                incomplete = true;
                continue;
            };
            if rows.is_empty() {
                if narrow {
                    text.push_str("\n\n   #  TURNS  LAST RECORDED");
                } else {
                    let index = if page.is_some() { " #  " } else { "" };
                    text.push_str(&format!(
                        "\n\n  {index}{:32}  {:>5}  {}",
                        "SESSION", "TURNS", "LAST RECORDED"
                    ));
                }
            }
            text.push_str("\n  ");
            if page.is_some() {
                numbers.push(id.clone());
                text.push_str(&format!("{:>2}  ", numbers.len()));
            }
            if !narrow {
                text.push_str(&id);
                text.push_str("  ");
            }
            text.push_str(&format!(
                "{turns:>5}  {}",
                recorded.map_or("Empty", Status::title)
            ));
            rows.push(json!({
                "session":id, "turns":turns, "latest":last, "recorded":recorded
            }));
            if rows.len() == usize::from(limit) {
                break;
            }
        }
    }
    if rows.is_empty() {
        text.push_str("\n  No sessions to show in this window.");
        if narrow {
            text.push_str("\n  /session new  Start saving tasks");
        } else if page.is_some() {
            text.push_str("\n  /session new  Start saving future task references.");
        }
    } else if narrow {
        text.push_str("\n\n  /session 1       Inspect and see ID\n  /session open 1  Continue there\n  /session new     Start a new chat");
    } else if page.is_some() {
        text.push_str("\n\n  /session 1  Inspect row 1    /session open 1  Continue there.\n  /session new  Start a saved session. A full ID works in place of a row.");
    } else {
        text.push_str("\n\n  Inspect with nymcode session ID or continue with nymcode chat --session ID.\n  Use the same --base and --state.");
    }
    if incomplete {
        text.push_str(if narrow {
            "\n  Some unavailable or out of scope."
        } else {
            "\n  Some checkpoints were outside this scope or unavailable."
        });
    }
    let (current, dir) = root(base)?;
    let now = dir.dir_metadata().map_err(|_| fail())?;
    if current != project || (now.dev(), now.ino()) != (prior.dev(), prior.ino()) {
        return Err(Problem::blocked("Project changed while listing sessions."));
    }
    clock.limits.permit(Some(&current), &[Right::Read])?;
    clock.guard()?;
    let status = ui.answer(
        &text,
        json!({
            "schema":"bolt.sessions/1", "sessions":rows, "freshness":"historical",
            "window":HISTORY_WINDOW, "incomplete":incomplete, "current":false,
            "context_restored":false, "grants_restored":0, "effects_replayed":0
        }),
    )?;
    if let Some(ids) = page {
        *ids = numbers;
    }
    Ok(status)
}

fn open_or_create(
    location: Option<&Path>,
    base: &Path,
    requested: &str,
    clock: &Clock,
    write: bool,
    exclusive: bool,
) -> Result<(String, PathBuf, Store)> {
    clock.guard()?;
    let create = requested == "new";
    let id = if create {
        super::id()?
    } else {
        requested.to_owned()
    };
    let name = file_name(&id)?;
    let (project, _) = root(base)?;
    let binding = context(&id, &project, &clock.limits, create || write)?;
    let store = Store::open_with(location, Some(&project), create, exclusive)?;
    if create {
        put(&store.dir, &name, &Checkpoint::empty(&id, binding).header())?;
    }
    Ok((id, project, store))
}

pub fn start_chat(
    location: Option<&Path>,
    project: &Path,
    id: &str,
    clock: &Clock,
) -> Result<(String, Option<String>, u32)> {
    let (id, project, store) = open_or_create(location, project, id, clock, true, false)?;
    let state = Checkpoint::read(&store, &id, None)?;
    state.matches(&id, &project, &clock.limits, true)?;
    state.prior(&store, &id, &project, &clock.limits)?;
    // The last journal may take time to read. Rebind the selection to
    // the project and policy that still exist after that read.
    state.matches(&id, &project, &clock.limits, true)?;
    clock.guard()?;
    Ok((id, state.latest(), state.count))
}

impl Command {
    pub fn run(self, location: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        if self.id == "new" && (self.forget || self.after.is_some() || self.audit) {
            return Err(Problem::blocked(
                "Select an existing session to page, audit or forget it.",
            ));
        }
        let (id, project, store) = open_or_create(
            location,
            &self.base,
            &self.id,
            clock,
            self.forget,
            self.confirm.is_some(),
        )?;
        let state = Checkpoint::read(&store, &id, self.after)?;
        state.matches(&id, &project, &clock.limits, self.forget)?;
        let prior = if self.audit {
            state.audit(&store, &id, &project, clock)?
        } else {
            state.prior(&store, &id, &project, &clock.limits)?
        };
        let latest = state.latest();
        let unit = if state.count == 1 { "turn" } else { "turns" };
        clock.guard()?;
        if self.forget {
            let key = hash_json("bolt.forget-session/1", &(&id, hex::encode(state.header())));
            if let Some(confirmation) = self.confirm {
                if key != confirmation
                    || Checkpoint::read(&store, &id, None)?.header() != state.header()
                {
                    return Err(Problem::blocked(
                        "Session changed. Preview the checkpoint again.",
                    ));
                }
                state.matches(&id, &project, &clock.limits, true)?;
                clock.guard()?;
                store.dir.remove_file(file_name(&id)?).map_err(|_| fail())?;
                sync_dir(&store.dir)?;
                return ui.answer(
                    "Session checkpoint removed. Task journals and accounting are retained.",
                    json!({"session":id,"removed":true,"tasks_removed":0}),
                );
            }
            return ui.answer(&format!("Preview · remove the checkpoint for {id} ({} {unit}). Tasks and accounting stay. Confirm with --forget --confirm {key}", state.count),
                json!({"session":id,"dry_run":true,"turns":state.count,"confirm":key,"tasks_removed":0}));
        }
        let mut text = format!(
            "Session {id} · {} {unit} · historical references",
            state.count
        );
        let mut turns = vec![];
        for (n, task) in &state.rows {
            text.push_str(&format!("\n  {n:5}  {task}"));
            turns.push(json!({"turn":n,"task":task}));
        }
        if let (Some(last), Some(recorded)) = (&latest, prior) {
            text.push_str(&format!(
                "\n  Latest · {last} · recorded {}",
                recorded.title()
            ));
        }
        let through = state.rows.last().map_or(state.count, |r| r.0);
        let (replay, checked) = if self.audit {
            text.push_str(
                "\n  Replayed every task journal and checked the order and recorded effects.",
            );
            ("all", state.count)
        } else {
            text.push_str("\n  Earlier task references may have expired.");
            ("latest", state.count.min(1))
        };
        text.push_str(" No permissions, prompts or actions restored.");
        if through < state.count {
            if ui.in_chat() {
                text.push_str(&format!(
                    "\n  More references · /session {id} after {through}"
                ));
            } else {
                text.push_str(&format!(
                    "\n  More references · nymcode session {id} --after {through}"
                ));
            }
        }
        state.matches(&id, &project, &clock.limits, false)?;
        clock.guard()?;
        ui.answer(&text,json!({"schema":"bolt.session/1","session":id,"turns":state.count,
            "latest":latest,"recorded":prior,"replay":replay,"journals_checked":checked,"entries":turns,"through":through,"more":through<state.count,
            "current":false,"context_restored":false,"grants_restored":0,"effects_replayed":0}))
    }
}

// Active checkpoints need their latest task for effect recovery. Expiry of
// older journals is independent. Treat any uncertain reference as a hold.
pub(super) fn holds(
    store: &Store,
    ids: &std::collections::BTreeSet<String>,
    clock: &Clock,
) -> Result<std::collections::BTreeSet<String>> {
    let mut result = std::collections::BTreeSet::new();
    let entries = store.dir.entries().map_err(|_| fail())?;
    for entry in entries {
        clock.guard()?;
        let name = entry.map_err(|_| fail())?.file_name();
        if let Some(id) = name
            .to_str()
            .and_then(|n| n.strip_prefix(PREFIX))
            .and_then(|n| n.strip_suffix(".bin"))
            && valid_hex(id, 32)
        {
            let Ok(state) = Checkpoint::read(store, id, None) else {
                return Ok(ids.clone());
            };
            if let Some(task) = state.latest()
                && ids.contains(&task)
            {
                result.insert(task);
            }
        }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn page_context_stays_bound_to_the_original_directory() {
        let a = tempfile::tempdir().unwrap();
        let b = tempfile::tempdir().unwrap();
        let id = "1".repeat(32);
        let mut limits = Limits::new(60, 1024);
        let (path, first) = root(a.path()).unwrap();
        let (_, other) = root(b.path()).unwrap();
        let held = first.dir_metadata().unwrap();
        let replacement = other.dir_metadata().unwrap();
        let original = context(&id, &path, &limits, false).unwrap();
        assert_eq!(original, context_for(&id, &path, &held, &limits).unwrap());
        let swapped = context_for(&id, &path, &replacement, &limits).unwrap();
        assert!(
            Checkpoint::empty(&id, swapped)
                .check_context(original)
                .is_err()
        );
        limits.policy_id = Some("a".repeat(64));
        assert_ne!(original, context_for(&id, &path, &held, &limits).unwrap());
    }

    #[test]
    fn full_checkpoint_digest_and_tail_pages_cross_exact_buffer_boundaries() {
        let id = "a".repeat(32);
        let mut checkpoint = Checkpoint::empty(&id, [7; 32]);
        let mut wire = checkpoint.header().to_vec();
        for i in 1..=MAX {
            let entry = [i as u8; ENTRY];
            let prefix = checkpoint.header()[40..].to_vec();
            checkpoint.hash.update(entry);
            checkpoint.count = i;
            wire.extend(entry);
            wire[..HEADER].copy_from_slice(&checkpoint.header());
            if [1, 12, 13, 255, 256, 257, 5000, MAX].contains(&i) {
                let state = Checkpoint::parse(&id, &mut wire.as_slice(), wire.len(), None).unwrap();
                assert_eq!(state.count, i);
                assert_eq!(state.last, Some(entry));
                assert_eq!(state.before.unwrap().as_slice(), prefix);
                assert_eq!(state.rows.last().unwrap().0, i);
                assert_eq!(state.rows.len(), i.min(PAGE) as usize);
                if i >= 260 {
                    let state = Checkpoint::parse(&id, &mut wire.as_slice(), wire.len(), Some(253))
                        .unwrap();
                    for (turn, task) in state.rows {
                        assert_eq!(task, hex::encode([turn as u8; 16]));
                    }
                }
            }
        }
        wire[4..8].copy_from_slice(&(MAX + 1).to_le_bytes());
        assert!(Checkpoint::parse(&id, &mut wire.as_slice(), wire.len() + ENTRY, None).is_err());
    }
}

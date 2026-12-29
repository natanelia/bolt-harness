//! Explicit private-state maintenance. Preview is read-only. A single
//! confirmation covers one task and the current preimages of its artifacts.
use super::*;
use crate::{policy::Right, ui::Ui};
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, io::Read};

const DAY: u64 = 86_400_000;
const PAGE: usize = 32;

#[derive(clap::Args)]
pub struct Gc {
    /// One full task ID. Omit to preview a page of private tasks.
    #[arg(long, conflicts_with = "after")]
    task: Option<String>,
    /// List tasks lexically after this ID.
    #[arg(long)]
    after: Option<String>,
    /// Include the named task before its normal expiry.
    #[arg(long, requires = "task")]
    forget: bool,
    /// Confirm the exact operation from a fresh preview.
    #[arg(long, requires = "task")]
    confirm: Option<String>,
}

fn validate(task: &str) -> Result<()> {
    if !valid_hex(task, 32) {
        Err(Problem::blocked("Use the full task ID."))
    } else {
        Ok(())
    }
}
pub(super) fn exists(dir: &Dir, name: &str) -> Result<bool> {
    match dir.symlink_metadata(name) {
        Ok(_) => Ok(true),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(e) => Err(Problem::io("Cannot inspect private task artifact", e)),
    }
}

pub(super) fn bytes(dir: &Dir, name: &str, limit: usize) -> Result<Option<Vec<u8>>> {
    exists(dir, name)?
        .then(|| read_checked(dir, name, limit))
        .transpose()
}
pub(super) fn remove(dir: &Dir, name: &str, original: &[u8], limit: usize) -> Result<()> {
    if bytes(dir, name, limit)?.as_deref() != Some(original) {
        return Err(Problem::recovery(
            "An artifact changed during maintenance. Inspect private state before continuing.",
        ));
    }
    dir.remove_file(name)
        .map_err(|e| Problem::io("Cannot remove a private artifact", e))?;
    sync_dir(dir)
}
// Same length-prefixed digest as problem::digest("bolt.removal-bytes/1", &[file]).
// Bind every original byte, including framing and JSON whitespace, while
// replaying. The private maintenance lock excludes cooperating writers.
struct Observed<R> {
    input: R,
    hash: Sha256,
}
impl<R: Read> Read for Observed<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let count = self.input.read(buf)?;
        self.hash.update(&buf[..count]);
        Ok(count)
    }
}
fn observe<T>(
    dir: &Dir,
    name: &str,
    consume: impl FnOnce(&mut dyn Read, usize) -> Result<T>,
) -> Result<(T, String)> {
    crate::source::with_journal(dir, name, LIMIT, |input, length| {
        let domain = b"bolt.removal-bytes/1";
        let hash = Sha256::new()
            .chain_update((domain.len() as u64).to_le_bytes())
            .chain_update(domain)
            .chain_update((length as u64).to_le_bytes());
        let mut reader = Observed { input, hash };
        let value = consume(&mut reader, length)?;
        Ok((value, hex::encode(reader.hash.finalize())))
    })
}

fn remove_journal(dir: &Dir, name: &str, expected: &str) -> Result<()> {
    let (_, actual) = observe(dir, name, |file, len| {
        let n = std::io::copy(&mut Read::take(file, len as u64), &mut std::io::sink())
            .map_err(|_| damaged())?;
        if n != len as u64 {
            return Err(damaged());
        }
        Ok(())
    })?;
    if actual != expected {
        return Err(Problem::recovery(
            "The journal changed during maintenance. Preview again.",
        ));
    }
    dir.remove_file(name)
        .map_err(|e| Problem::io("Cannot remove a private artifact", e))?;
    sync_dir(dir)
}

fn pin_bytes(r: &Receipt) -> Vec<u8> {
    hash_json("bolt.pin/1", &(&r.task, r.binding(), &r.revision)).into_bytes()
}

pub fn pin(
    location: Option<&Path>,
    clock: &Clock,
    ui: &mut Ui,
    task: &str,
    set: bool,
) -> Result<Status> {
    validate(task)?;
    let store = Store::open_with(location, None, false, true)?;
    let receipt = store.read(task)?;
    clock
        .limits
        .permit(Some(&receipt.scope.root), &[Right::Retain])?;
    let file = format!("{task}.pin");
    let expected = pin_bytes(&receipt);
    let prior = bytes(&store.dir, &file, 128)?;
    if prior.as_ref().is_some_and(|v| v != &expected) {
        return Err(damaged());
    }
    clock.guard()?;
    if set && prior.is_none() {
        put(&store.dir, &file, &expected)?;
    }
    if !set && prior.is_some() {
        remove(&store.dir, &file, &expected, 128)?;
    }
    let text = if set {
        "Pinned. Evidence freshness is unchanged."
    } else {
        "Pin released. Nothing was deleted."
    };
    ui.bind(task);
    ui.answer(text, json!({"task":task,"pinned":set,"deleted":false}))
}

// Retain no source paths, prompts, patches, answer text, references or
// observation bodies after the shorter window. This cannot become a receipt.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Summary {
    schema: String,
    task: String,
    recorded: Status,
    ended_ms: u64,
    policy: Option<String>,
    decisions: u32,
    billed_microusd: Option<u64>,
    journal_digest: String,
}
impl Summary {
    fn encode(&self) -> Vec<u8> {
        serde_json::to_vec(&(self, hash_json("bolt.retained/1", self))).unwrap()
    }
    fn read(id: &str, data: &[u8]) -> Result<Self> {
        let (summary, _): (Self, String) = serde_json::from_slice(data).map_err(|_| damaged())?;
        if summary.schema != "bolt.retained/1"
            || summary.task != id
            || !valid_hex(&summary.journal_digest, 64)
            || summary.recorded == Status::Unresolved
            || data != summary.encode()
        {
            return Err(damaged());
        }
        Ok(summary)
    }
}

#[derive(Copy, Clone, Serialize, Debug, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Action {
    Keep,
    Redact,
    Purge,
}
fn choose(age: u64, full: bool, forget: bool, held: bool) -> Action {
    if held {
        Action::Keep
    } else if forget || age >= 30 * DAY {
        Action::Purge
    } else if full && age >= 7 * DAY {
        Action::Redact
    } else {
        Action::Keep
    }
}
struct Plan {
    task: String,
    action: Action,
    report: Value,
    journal: Option<String>,
    review: Option<Vec<u8>>,
    retained: Option<Vec<u8>>,
    summary: Vec<u8>,
    derived: Vec<(String, Vec<u8>)>,
}
impl Plan {
    fn apply(self, store: &Store, confirmation: &str, clock: &Clock) -> Result<Value> {
        if self.action == Action::Keep || self.report["confirm"].as_str() != Some(confirmation) {
            return Err(Problem::blocked(
                "The task is held or the confirmation no longer matches. Preview again.",
            ));
        }
        let id = &self.task;
        let dir = &store.dir;
        clock.guard()?;
        clock.limits.permit(None, &[Right::Retain])?;
        if exists(dir, &format!("{id}.pin"))? {
            return Err(Problem::blocked("Task is pinned."));
        }
        let retained = format!("{id}.retained");
        // First install the replacement. A crash with both copies leaves
        // the journal authoritative and allows an identical fresh plan.
        if self.action == Action::Redact && self.retained.is_none() {
            put(dir, &retained, &self.summary)?;
            if read_checked(dir, &retained, 2048)? != self.summary {
                return Err(damaged());
            }
        }
        for (path, body) in self.derived {
            remove(dir, &path, &body, 4096)?;
        }
        if let Some(note) = self.review {
            remove(dir, &format!("{id}.review"), &note, 2048)?;
        }
        if self.action == Action::Purge
            && let Some(old) = self.retained
        {
            remove(dir, &retained, &old, 2048)?;
        }
        if let Some(digest) = self.journal {
            remove_journal(dir, &format!("{id}.nymcode"), &digest)?;
        }
        Ok(
            json!({"applied":self.action,"task":id,"external_retention":"unknown","accounting_ledger":"preserved"}),
        )
    }
}

impl Store {
    fn each(&self, clock: &Clock, mut visit: impl FnMut(&str, &str) -> Result<()>) -> Result<()> {
        let io = |e| Problem::io("Cannot list private tasks", e);
        for entry in self.dir.entries().map_err(io)? {
            clock.guard()?;
            let Some(file) = entry.map_err(io)?.file_name().to_str().map(str::to_owned) else {
                continue;
            };
            if let Some((id, kind)) = file.split_once('.')
                && valid_hex(id, 32)
                && matches!(kind, "nymcode" | "retained")
            {
                visit(id, kind)?;
            }
        }
        Ok(())
    }

    fn plan_removal(
        &self,
        task: &str,
        clock: &Clock,
        forget: bool,
        hold: Option<&str>,
    ) -> Result<Plan> {
        let file = format!("{task}.nymcode");
        let retained = bytes(&self.dir, &format!("{task}.retained"), 2048)?;
        let mut hold = hold;
        let full = exists(&self.dir, &file)?;
        let summary = if full {
            let ((mut r, _), journal_digest) = observe(&self.dir, &file, |file, length| {
                validate_frames(task, Frames::new(file, length), &mut |_| {})?.complete()
            })?;
            r.authority()?;
            self.observe_install(&mut r);
            if r.outstanding() || r.status == Status::Unresolved {
                hold = Some("unresolved effect");
            }
            if let Some(pin) = bytes(&self.dir, &format!("{task}.pin"), 128)? {
                if pin != pin_bytes(&r) {
                    return Err(damaged());
                }
                hold = Some("pinned");
            }
            self.feedback(&r)?;
            let summary = Summary {
                schema: "bolt.retained/1".into(),
                task: task.into(),
                recorded: r.status,
                ended_ms: r.started_ms.saturating_add(r.elapsed_us.div_ceil(1000)),
                policy: r.limits.policy_id,
                decisions: r.usage.decisions,
                billed_microusd: r.usage.billed_microusd,
                journal_digest,
            };
            if retained.as_ref().is_some_and(|v| *v != summary.encode()) {
                return Err(damaged());
            }
            summary
        } else {
            if exists(&self.dir, &format!("{task}.pin"))? {
                return Err(damaged());
            }
            Summary::read(
                task,
                retained
                    .as_deref()
                    .ok_or_else(|| Problem::blocked("Unknown task."))?,
            )?
        };
        if summary.policy != clock.limits.policy_id {
            return Err(Problem::blocked("The task belongs to another policy."));
        }
        if hold.is_none()
            && (exists(&self.dir, &format!("{task}-original"))?
                || exists(&self.dir, &format!("{task}.install"))?
                || exists(&self.dir, &format!("{task}.installed"))?)
        {
            hold = Some("project save and private originals");
        }
        for ext in ["cleanup", "resolved"] {
            if exists(&self.dir, &format!("{task}.{ext}"))? {
                hold = Some("recovery ledger");
            }
        }
        let review = bytes(&self.dir, &format!("{task}.review"), 2048)?;
        if !full && review.is_some() {
            return Err(damaged());
        }
        let now = wall_ms();
        if now < summary.ended_ms {
            hold = Some("clock uncertainty");
        }
        let action = choose(
            now.saturating_sub(summary.ended_ms),
            full,
            forget,
            hold.is_some(),
        );
        let derived = learn::artifacts(&self.dir, task)?;
        let confirmation = (action != Action::Keep).then(|| {
            hash_json(
                "bolt.removal/1",
                &(&summary, action, &review, &derived, &retained, forget, full),
            )
        });
        let report = json!({"task":task,"action":action,"hold":hold,"confirm":confirmation,
            "journal":full,"feedback":review.is_some(),"derived_files":derived.len(),"recorded":summary.recorded,
            "evidence_until_ms":summary.ended_ms.saturating_add(7*DAY),"receipt_until_ms":summary.ended_ms.saturating_add(30*DAY)});
        Ok(Plan {
            task: task.into(),
            action,
            derived,
            report,
            journal: full.then(|| summary.journal_digest.clone()),
            review,
            retained,
            summary: summary.encode(),
        })
    }
}

impl Gc {
    pub fn run(self, location: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        if let Some(id) = self.task.as_ref().or(self.after.as_ref()) {
            validate(id)?;
        }
        clock.limits.permit(None, &[Right::Retain])?;
        let store = Store::open_with(location, None, false, self.confirm.is_some())?;
        let mut ids = BTreeSet::new();
        let mut more = false;
        if let Some(task) = self.task.as_ref() {
            ids.insert(task.clone());
        } else {
            store.each(clock, |id, _| {
                if self.after.as_ref().is_none_or(|v| id > v.as_str()) {
                    ids.insert(id.to_owned());
                    if ids.len() > PAGE {
                        ids.pop_last();
                        more = true;
                    }
                }
                Ok(())
            })?;
        }
        // A parent is protected while any child still depends on it.
        // If a journal is unreadable, its parent may be among the selected
        // tasks. Refuse deletion until the ambiguity is resolved.
        let mut parents = BTreeSet::new();
        let mut uncertain = false;
        store.each(clock, |id, kind| {
            if kind == "nymcode" {
                match store.load(id) {
                    Ok((r, _)) => {
                        if let Some(p) = r.parent
                            && ids.contains(&p.task)
                        {
                            parents.insert(p.task);
                        }
                    }
                    Err(_) => uncertain = true,
                }
            }
            Ok(())
        })?;
        let sessions = session::holds(&store, &ids, clock)?;
        let mut reports = Vec::new();
        let mut text = String::from(
            "Private history · preview only · accounting ledgers and external copies excluded",
        );
        for id in ids {
            clock.guard()?;
            let hold = if uncertain {
                Some("unreadable journal may have a parent")
            } else if sessions.contains(&id) {
                Some("session checkpoint")
            } else if parents.contains(&id) {
                Some("private branch")
            } else {
                None
            };
            let plan = match store.plan_removal(&id, clock, self.forget, hold) {
                Ok(plan) => plan,
                Err(_) if self.task.is_none() => {
                    text.push_str(&format!("\n  {id}  held · unavailable"));
                    reports.push(json!({"task":id,"action":"keep","hold":"unavailable"}));
                    continue;
                }
                Err(error) => return Err(error),
            };
            if let Some(key) = self.confirm.as_deref() {
                let report = plan.apply(&store, key, clock)?;
                return ui.answer(&format!("Applied {} to private task {id}. Independent accounting ledgers are retained.",report["applied"].as_str().unwrap_or_default()),report);
            }
            let report = plan.report;
            text.push_str(&format!(
                "\n  {id}  {}  {}",
                report["action"].as_str().unwrap_or_default(),
                report["hold"].as_str().unwrap_or_default()
            ));
            if let Some(key) = report["confirm"].as_str() {
                text.push_str(&format!(
                    "\n  nymcode gc --task {id} {}--confirm {key}",
                    if self.forget { "--forget " } else { "" }
                ));
            }
            reports.push(report);
        }
        if more && let Some(last) = reports.last() {
            text.push_str(&format!(
                "\n  More · nymcode gc --after {}",
                last["task"].as_str().unwrap_or_default()
            ));
        }
        clock.limits.permit(None, &[Right::Retain])?;
        ui.answer(
            &text,
            json!({"dry_run":true,"tasks":reports,"more":more,"accounting_ledger":"preserved"}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(unix)]
    use crate::problem::digest;

    #[cfg(unix)]
    #[test]
    fn removal_requires_the_digest_of_every_original_byte() {
        let work = tempfile::tempdir().unwrap();
        let store = Store::open_with(Some(&work.path().join("state")), None, true, true).unwrap();
        let file = "held.nymcode";
        let body = vec![b'x'; 64 * 1024 + 1];
        put(&store.dir, file, &body).unwrap();
        let mut changed = body.clone();
        changed[32768] = b'y';
        let key = |bytes: &[u8]| digest("bolt.removal-bytes/1", &[bytes]);
        assert!(remove_journal(&store.dir, file, &key(&changed)).is_err());
        assert_eq!(read_checked(&store.dir, file, LIMIT).unwrap(), body);
        remove_journal(&store.dir, file, &key(&body)).unwrap();
        assert!(!exists(&store.dir, file).unwrap());
    }
    #[test]
    #[cfg(unix)]
    fn redaction_preserves_a_minimal_summary_and_can_resume_a_dual_copy() {
        let now = wall_ms();
        let clock = Clock::new(Limits::new(30, 1024), Default::default());
        for resumed in [false, true] {
            let work = tempfile::tempdir().unwrap();
            let db = Store::open_with(Some(&work.path().join("state")), None, true, true).unwrap();
            let task = "d".repeat(32);
            let journal = b"sensitive observation".to_vec();
            let note = b"feedback".to_vec();
            let name = format!("{task}.retained");
            let decisions = if resumed { 257 } else { 2 };
            let summary = Summary {
                schema: "bolt.retained/1".into(),
                task: task.clone(),
                recorded: Status::Answered,
                ended_ms: now - 8 * DAY,
                policy: None,
                decisions,
                billed_microusd: None,
                journal_digest: digest("bolt.removal-bytes/1", &[&journal]),
            }
            .encode();
            assert_eq!(Summary::read(&task, &summary).unwrap().decisions, decisions);
            put(&db.dir, &format!("{task}.nymcode"), &journal).unwrap();
            put(&db.dir, &format!("{task}.review"), &note).unwrap();
            if resumed {
                put(&db.dir, &name, &summary).unwrap();
            }
            let plan = Plan {
                task: task.clone(),
                action: Action::Redact,
                derived: vec![],
                report: json!({"confirm":"test"}),
                journal: Some(digest("bolt.removal-bytes/1", &[&journal])),
                review: Some(note),
                retained: resumed.then(|| summary.clone()),
                summary,
            };
            plan.apply(&db, "test", &clock).unwrap();
            assert!(!exists(&db.dir, &format!("{task}.nymcode")).unwrap());
            assert!(!exists(&db.dir, &format!("{task}.review")).unwrap());
            assert!(
                !String::from_utf8(read_checked(&db.dir, &name, 2048).unwrap())
                    .unwrap()
                    .contains("sensitive")
            );
            assert_eq!(
                db.plan_removal(&task, &clock, false, None).unwrap().action,
                Action::Keep
            );
            let purge = db.plan_removal(&task, &clock, true, None).unwrap();
            let key = purge.report["confirm"].as_str().unwrap().to_owned();
            purge.apply(&db, &key, &clock).unwrap();
            assert!(!exists(&db.dir, &name).unwrap());
        }
    }

    #[test]
    fn deadlines_cannot_override_a_hold_or_recreate_evidence() {
        assert_eq!(choose(7 * DAY - 1, true, false, false), Action::Keep);
        assert_eq!(choose(7 * DAY, true, false, false), Action::Redact);
        assert_eq!(choose(7 * DAY, false, false, false), Action::Keep);
        assert_eq!(choose(30 * DAY, false, false, false), Action::Purge);
        assert_eq!(choose(30 * DAY, true, false, false), Action::Purge);
        assert_eq!(choose(0, true, true, false), Action::Purge);
        assert_eq!(choose(40 * DAY, true, true, true), Action::Keep);
    }
}

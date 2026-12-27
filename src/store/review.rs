//! One explicit human assessment of a private candidate. The note is
//! separate from its receipt and never changes the checker verdict.
use super::*;
use crate::source::{with_journal, with_written};
use std::io::Read;

const MAX_NOTE: usize = 2048;

fn review_bytes(file: &mut File, length: usize) -> Result<Vec<u8>> {
    if length > MAX_NOTE {
        return Err(damaged());
    }
    let mut bytes = vec![0; length];
    file.read_exact(&mut bytes).map_err(|_| damaged())?;
    Ok(bytes)
}

fn readback(dir: &Dir, name: &str, file: &mut File, expected: &[u8]) -> Result<()> {
    let bytes = with_written(dir, name, file, expected.len(), review_bytes)?;
    if bytes != expected {
        return Err(damaged());
    }
    Ok(())
}

fn append(file: &mut File, data: &[u8]) -> Result<()> {
    file.write_all(data)
        .and_then(|_| file.sync_all())
        .map_err(|_| Problem::recovery("Cannot persist the review."))
}

// A failed save must not leave visible feedback. Clear the new file using
// its locked descriptor and check its binding before removing our own name.
// A second failure requires inspection. Never retry a decision implicitly.
fn withdraw(dir: &Dir, name: &str, file: &mut File) -> Result<()> {
    let incomplete =
        || Problem::recovery("Review recovery is uncertain. Inspect the task before continuing.");
    file.set_len(0)
        .and_then(|_| file.sync_all())
        .map_err(|_| incomplete())?;
    readback(dir, name, file, &[]).map_err(|_| incomplete())?;
    dir.remove_file(name).map_err(|_| incomplete())?;
    sync_dir(dir).map_err(|_| incomplete())
}

#[derive(Clone, Copy, clap::ValueEnum, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Judgment {
    Accept,
    Reject,
    Revise,
}

impl Judgment {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Accept => "accept",
            Self::Reject => "reject",
            Self::Revise => "revise",
        }
    }
}

#[derive(Clone, Copy, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Timing {
    #[default]
    Reported,
    PromptElapsed,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Note {
    task: String,
    revision: String,
    action: Judgment,
    review_ms: u64,
    recorded_ms: u64,
    // Notes created before interactive review are always self-reported.
    #[serde(default)]
    time_source: Timing,
}

impl Store {
    pub(crate) fn note(
        &self,
        r: &Receipt,
        action: Judgment,
        revision: &str,
        review_ms: u64,
        time_source: Timing,
        clock: &Clock,
    ) -> Result<()> {
        if r.revision != revision || r.patch.is_empty() {
            return Err(Problem::blocked(
                "Record accept, reject or revise for the exact reviewed candidate.",
            ));
        }
        clock.guard()?;
        if self.read(&r.task)? != *r || self.feedback(r)?.is_some() {
            return Err(Problem::stale(
                "The receipt changed or this candidate already has a review. No note was replaced.",
            ));
        }
        let identity = r.review_identity()?;
        let note = Note {
            task: r.task.clone(),
            revision: r.revision.clone(),
            action,
            review_ms,
            recorded_ms: wall_ms(),
            time_source,
        };
        let bytes = serde_json::to_vec(&note).map_err(|_| damaged())?;
        clock
            .limits
            .permit(Some(&r.scope.root), &[crate::policy::Right::Read])?;
        clock.guard()?;
        // Exclusive creation also excludes two simultaneous reviewers
        // that both saw the absence of a note at preview time.
        let name = format!("{}.review", r.task);
        let prefix = bytes
            .strip_suffix(b"}")
            .filter(|_| bytes.len() <= MAX_NOTE)
            .ok_or_else(damaged)?;
        let file = create_file(&self.dir, &name, true)?.into_std();
        file.try_lock()
            .map_err(|_| Problem::recovery("Cannot lock the new review."))?;
        let mut file = File::from_std(file);
        let saved = (|| {
            // First persist the decision and its directory entry as an
            // incomplete JSON object. A crash up to the closing delimiter
            // cannot be mistaken for a completed note by any reader.
            append(&mut file, prefix)?;
            sync_dir(&self.dir)
                .map_err(|_| Problem::recovery("Cannot sync the review directory."))?;
            readback(&self.dir, &name, &mut file, prefix)?;
            if self.read(&r.task)? != *r {
                return Err(Problem::stale("The reviewed receipt changed."));
            }
            if r.review_identity()? != identity {
                return Err(Problem::stale(
                    "A saved project file changed during review.",
                ));
            }
            clock.guard()?;
            append(&mut file, b"}")?;
            readback(&self.dir, &name, &mut file, &bytes)
        })();
        if let Err(problem) = saved {
            withdraw(&self.dir, &name, &mut file)?;
            return Err(Problem::new(
                problem.status,
                format!("{} The new review was withdrawn.", problem.reason),
            ));
        }
        Ok(())
    }

    pub fn feedback(&self, r: &Receipt) -> Result<Option<Value>> {
        let file = format!("{}.review", r.task);
        if !retention::exists(&self.dir, &file)? {
            return Ok(None);
        }
        let bytes = with_journal(&self.dir, &file, MAX_NOTE, review_bytes)?;
        let note: Note = serde_json::from_slice(&bytes).map_err(|_| damaged())?;
        if note.task != r.task || note.revision != r.revision || r.patch.is_empty() {
            return Err(damaged());
        }
        Ok(Some(serde_json::to_value(note).map_err(|_| damaged())?))
    }
}

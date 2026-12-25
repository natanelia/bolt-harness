//! One explicit human assessment of a private candidate. The note is
//! separate from its receipt and never changes the checker verdict.
use super::*;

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
        r.current()?;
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
        put(&self.dir, &format!("{}.review", r.task), &bytes)
    }

    pub fn feedback(&self, r: &Receipt) -> Result<Option<Value>> {
        let file = format!("{}.review", r.task);
        let Some(bytes) = retention::bytes(&self.dir, &file, 2048)? else {
            return Ok(None);
        };
        let note: Note = serde_json::from_slice(&bytes).map_err(|_| damaged())?;
        if note.task != r.task || note.revision != r.revision || r.patch.is_empty() {
            return Err(damaged());
        }
        Ok(Some(serde_json::to_value(note).map_err(|_| damaged())?))
    }
}

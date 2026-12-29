//! An opt-in, local proposal references reviewed evidence. It cannot
//! register tools, modify a prompt, grant access or dispatch a model.
use super::*;
use crate::{policy::Right, ui::Ui};
use retention::{bytes, remove};

const CAP: usize = 4096;
const DAY: u64 = 86_400_000;

#[derive(clap::Subcommand)]
pub enum Learn {
    /// Remember an explicitly accepted, verified deterministic recipe.
    Propose {
        /// Exact reviewed task. Also the suggestion ID.
        id: String,
        /// Short local label. No email or credentials.
        #[arg(long)]
        owner: String,
        #[arg(long)]
        experiment: String,
        /// Reported one-time discovery and evaluation cost in milliseconds.
        #[arg(long)]
        discovery_ms: u64,
        /// Time to find, preview and approve this recipe, outside the checked run.
        #[arg(long)]
        preview_ms: u64,
        /// Maximum lifetime. Original evidence can expire sooner.
        #[arg(long,default_value_t=7,value_parser=clap::value_parser!(u8).range(1..=7))]
        days: u8,
    },
    /// Show one fresh local suggestion and the scope that invalidates it.
    Show { id: String },
    /// Compare one independently accepted control for the identical result.
    Compare {
        id: String,
        #[arg(long)]
        control: String,
    },
    /// Revoke a suggestion. Retain the original task and review.
    Revert { id: String },
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Proposal {
    schema: String,
    task: String,
    owner: String,
    experiment: String,
    scope: String,
    created_ms: u64,
    expires_ms: u64,
    discovery_ms: u64,
    preview_ms: u64,
}

fn label(value: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 48
        || !value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
    {
        return Err(Problem::blocked(
            "Use a short owner and experiment label with letters, digits, hyphens or underscores.",
        ));
    }
    crate::source::safe_text(value)
}
fn scope(r: &Receipt, review: &Value) -> String {
    hash_json(
        "bolt.suggestion-scope/1",
        &(r.binding(), &r.revision, &r.recipe, review),
    )
}

pub(super) fn artifacts(dir: &Dir, id: &str) -> Result<Vec<(String, Vec<u8>)>> {
    let mut result = Vec::new();
    let file = format!("{id}.learn");
    if let Some(data) = bytes(dir, &file, CAP)? {
        let (item, _): (Proposal, String) = serde_json::from_slice(&data).map_err(|_| damaged())?;
        if item.schema != "bolt.suggestion/1" || item.task != id || item.encode() != data {
            return Err(damaged());
        }
        result.push((file, data));
    }
    let stop = format!("{id}.revoked");
    if let Some(data) = bytes(dir, &stop, 128)? {
        if data != hash_json("bolt.suggestion-revocation/1", &id).as_bytes() {
            return Err(damaged());
        }
        result.push((stop, data));
    }
    Ok(result)
}

impl Proposal {
    fn encode(&self) -> Vec<u8> {
        serde_json::to_vec(&(self, hash_json("bolt.suggestion/1", self))).unwrap()
    }
    fn read(r: &Receipt, review: &Value, data: &[u8]) -> Result<Self> {
        let (item, _): (Self, String) = serde_json::from_slice(data).map_err(|_| damaged())?;
        label(&item.owner)?;
        label(&item.experiment)?;
        if item.schema != "bolt.suggestion/1"
            || item.task != r.task
            || item.encode() != data
            || item.scope != scope(r, review)
            || item.expires_ms > r.started_ms.saturating_add(7 * DAY)
            || item.created_ms < r.started_ms
        {
            return Err(damaged());
        }
        if !(item.created_ms..item.expires_ms).contains(&wall_ms()) {
            return Err(Problem::stale("Local suggestion expired. No reuse."));
        }
        Ok(item)
    }
    fn display(&self, r: &Receipt, ui: &mut Ui) -> Result<Status> {
        let binding = r.recipe.as_ref().ok_or_else(damaged)?;
        let detail = json!({
            "proposal":self,"rule":binding.rule,"matcher":binding.matcher,
            "checker":r.checker,"base":r.scope.revision,"sites":binding.sites,
            "contract":r.frozen.as_ref().map(|f|&f.id),
            "observation":"A human accepted the independently checked import redirect.",
            "preconditions":"Same project, source bytes, grants, contract, matcher, build, review and policy. A new preview and explicit approval are required.",
            "expected_saving":"Avoid model decisions to recreate the known import changes.",
            "risk":"Import resolution or runtime behavior may change outside the declared checks.",
            "counterexample":"A wildcard, dynamic or nested import can require a different operation.",
            "fallback":"Return to normal investigation or a reviewed project tool.",
            "disable":"Stale evidence, changed acceptance, lost authority, expiry or revocation.",
            "enabled_by_default":false,"grants":0,"provider_calls":0
        });
        let text = format!(
            "Local proposal {} · {} sites · {} · experimental\n  Owner     {} · experiment {}\n  Rule      {}\n  Scope     {}\n  Purpose   {}\n  Guard     {}\n  Risk      {}\n  Example   {}\n  Fallback  {}\n  Expires   {} ms UTC · no automatic use or additional rights",
            r.task,
            binding.sites,
            binding.matcher,
            self.owner,
            self.experiment,
            detail["rule"],
            self.scope,
            detail["expected_saving"].as_str().unwrap(),
            detail["preconditions"].as_str().unwrap(),
            detail["risk"].as_str().unwrap(),
            detail["counterexample"].as_str().unwrap(),
            detail["fallback"].as_str().unwrap(),
            self.expires_ms
        );
        ui.answer(&text, detail)
    }
}

fn accepted(store: &Store, r: &Receipt) -> Result<Value> {
    if r.status != Status::Verified || r.parent.is_some() || r.explain_change {
        return Err(Problem::blocked(
            "Select a verified standalone patch without follow-up work.",
        ));
    }
    let review = store
        .feedback(r)?
        .filter(|v| v["action"] == "accept")
        .ok_or_else(|| {
            Problem::blocked("An explicit acceptance review of this exact patch is required.")
        })?;
    r.current()?;
    Ok(review)
}

fn compare(
    proposal: &Proposal,
    r: &Receipt,
    review: &Value,
    store: &Store,
    control: &str,
    clock: &Clock,
    ui: &mut Ui,
) -> Result<Status> {
    let other = store.read(control)?;
    let other_review = accepted(store, &other)?;
    if other.task == r.task
        || other.recipe.is_some()
        || other.scope != r.scope
        || other.checker != r.checker
        || other.frozen != r.frozen
        || other.revision != r.revision
        || other.limits != r.limits
        || other.patch != r.patch
    {
        return Err(Problem::blocked(
            "Use a distinct accepted non-recipe control with identical scope, contract, limits and result.",
        ));
    }
    let trial = |receipt: &Receipt, note: &Value, preparation: u64| {
        json!({"task":receipt.task,"mode":receipt.intent,"provider":receipt.provider,
            "elapsed_us":receipt.elapsed_us,"decisions":receipt.usage.decisions,
            "preparation_ms":preparation,"review_ms":note["review_ms"],"review_time_source":note["time_source"],
            "billed_microusd":receipt.usage.billed_microusd,
            "first_eligible_us":receipt.trace.first_valid_candidate_us})
    };
    let delta = i128::from(other.elapsed_us)
        - i128::from(r.elapsed_us)
        - i128::from(proposal.preview_ms) * 1000;
    let delta = i64::try_from(delta)
        .map_err(|_| Problem::blocked("Reported preparation time exceeds the comparison range."))?;
    let payback = if delta > 0 {
        proposal
            .discovery_ms
            .checked_mul(1000)
            .map(|ms| ms.div_ceil(delta as u64))
    } else {
        None
    };
    let view = json!({"schema":"bolt.suggestion-comparison/1","experiment":proposal.experiment,
        "candidate":r.revision,"control":trial(&other,&other_review,0),"recipe":trial(r,review,proposal.preview_ms),
        "observed_difference_us":delta,"discovery_ms":proposal.discovery_ms,
        "idealized_break_even_uses":payback,"paired_examples":1,
        "decision":"experimental","promoted":false,"provider_calls":0,
        "limits":"One previously accepted pair. Control starts at submission. Control preparation outside NymCode is unknown. Human review is reported separately. No measured coverage, misses, maintenance, randomization, follow-up or cross-project estimate."});
    clock.guard()?;
    r.current()?;
    clock.limits.permit(Some(&r.scope.root), &[Right::Learn])?;
    let interval = |note: &Value| {
        let label = if note["time_source"] == "prompt_elapsed" {
            "at confirmation prompt"
        } else {
            "reported review"
        };
        format!("{} ms {label}", note["review_ms"])
    };
    let text = format!(
        "Experimental · one historical pair · no promotion\n  Control   {} μs · {} decisions · {}\n  Recipe    {} μs + {} ms preparation · {}\n  Difference {delta} μs before human review · {} ms one-time discovery\n  {}",
        other.elapsed_us,
        other.usage.decisions,
        interval(&other_review),
        r.elapsed_us,
        proposal.preview_ms,
        interval(review),
        proposal.discovery_ms,
        view["limits"].as_str().unwrap()
    );
    ui.answer(&text, view)
}

impl Learn {
    pub fn run(self, location: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        let id = match &self {
            Self::Propose { id, .. }
            | Self::Show { id }
            | Self::Compare { id, .. }
            | Self::Revert { id } => id.clone(),
        };
        let mutate = matches!(self, Self::Propose { .. } | Self::Revert { .. });
        let store = Store::open_with(location, None, false, mutate)?;
        let r = store.read(&id)?;
        let file = format!("{id}.learn");
        let stop = format!("{id}.revoked");
        let payload = bytes(&store.dir, &file, CAP)?;
        let revoked = bytes(&store.dir, &stop, 128)?;
        let expected = hash_json("bolt.suggestion-revocation/1", &id).into_bytes();
        if revoked.as_ref().is_some_and(|v| *v != expected) {
            return Err(damaged());
        }
        ui.bind(&id);
        clock.guard()?;
        if matches!(self, Self::Revert { .. }) {
            if payload.is_none() && revoked.is_none() {
                return Err(Problem::blocked("No local suggestion to revoke."));
            }
            artifacts(&store.dir, &id)?;
            if revoked.is_none() {
                put(&store.dir, &stop, &expected)?;
            }
            if let Some(blob) = payload {
                remove(&store.dir, &file, &blob, CAP)?;
            }
            return ui.answer(
                "Suggestion revoked. No task, review or project file changed.",
                json!({"revoked":true,"task":id,"provider_calls":0}),
            );
        }
        clock.limits.permit(Some(&r.scope.root), &[Right::Learn])?;
        if revoked.is_some() {
            return Err(Problem::blocked(
                "Local suggestion revoked. Use a freshly reviewed task.",
            ));
        }
        if r.recipe.is_none() {
            return Err(Problem::blocked("Select a reviewed import recipe."));
        }
        let review = accepted(&store, &r)?;
        if let Self::Propose {
            owner,
            experiment,
            discovery_ms,
            preview_ms,
            days,
            ..
        } = self
        {
            if payload.is_some() {
                return Err(Problem::blocked(
                    "This task already has a proposal. Use learn show.",
                ));
            }
            label(&owner)?;
            label(&experiment)?;
            let now = wall_ms();
            let proposal = Proposal {
                schema: "bolt.suggestion/1".into(),
                task: id,
                owner,
                experiment,
                created_ms: now,
                expires_ms: now
                    .saturating_add(u64::from(days) * DAY)
                    .min(r.started_ms.saturating_add(7 * DAY)),
                scope: scope(&r, &review),
                discovery_ms,
                preview_ms,
            };
            let data = proposal.encode();
            Proposal::read(&r, &review, &data)?;
            clock.guard()?;
            clock.limits.permit(Some(&r.scope.root), &[Right::Learn])?;
            put(&store.dir, &file, &data)?;
            return proposal.display(&r, ui);
        }
        let proposal = Proposal::read(
            &r,
            &review,
            &payload.ok_or_else(|| Problem::blocked("No proposal for this task."))?,
        )?;
        if let Self::Compare { control, .. } = self {
            compare(&proposal, &r, &review, &store, &control, clock, ui)
        } else {
            proposal.display(&r, ui)
        }
    }
}

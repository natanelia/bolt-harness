//! Rebuild the selected bytes under current authority. Classification comes
//! from the frozen suite and the same path rules used to admit edits.
use super::*;
use crate::{
    policy::Right,
    source::{Manifest, protected_role},
    ui::{self, Ui},
};

#[derive(clap::Args)]
pub struct Apply {
    id: String,
    /// Show a read-only publication preflight, including the full patch.
    #[arg(long, conflicts_with = "export_only")]
    preview: bool,
    /// Export a forward and inverse pair to a fresh, private directory instead.
    #[arg(long, value_name = "DIR")]
    export_only: Option<PathBuf>,
    /// Refuse any candidate other than this full reviewed revision.
    #[arg(long)]
    revision: Option<String>,
}

pub struct Impact {
    report: Value,
    summary: String,
}

impl Impact {
    pub fn show(self, ui: &mut Ui) -> Result<()> {
        ui.progress("impact", self.report, &self.summary)
    }
}

fn image(m: &Manifest) -> Value {
    if m.present {
        json!({"mode":format!("{:04o}",m.mode),"bytes":m.bytes,"content":m.content})
    } else {
        Value::Null
    }
}

impl Receipt {
    /// Produces no fresh impact claim if a required input is stale. A
    /// historical diff remains available through ordinary review.
    pub fn impact(&self) -> Result<Option<Impact>> {
        self.basis()?;
        if self.host == Some(true) {
            self.scope.postimage(&self.revision)?;
            return Ok(None);
        }
        let base = self.scope.revalidate()?;
        let Some(candidate) = self.checked_candidate(&base, None)? else {
            return Ok(None);
        };
        let mut changed = vec![];
        let mut protected = vec![];
        let mut creates = 0;
        let mut deletions = 0;
        let mut lines = String::new();
        let mut held = String::new();
        for (path, entry) in &self.scope.entries {
            let suite = self.frozen.as_ref().is_some_and(|f| {
                (0..f.plan.members()).any(|i| f.plan.member(i) == Some(path.as_str()))
            });
            let role = if suite {
                Some("required_test")
            } else {
                protected_role(path)
            };
            let old = &entry.manifest;
            if candidate[path] == base[path] {
                if let Some(role) = role {
                    protected.push(json!({"path":path,"role":role,"input":image(old)}));
                    held.push_str(&format!("\n              held    {path}  ({role})"));
                }
                continue;
            }
            if !entry.writable || role.is_some() {
                return Err(Problem::blocked(
                    "A protected input appears in the changed paths.",
                ));
            }
            let new = entry.image(&candidate[path]);
            let action = if !new.present {
                deletions += 1;
                "delete"
            } else if old.present {
                "edit"
            } else {
                creates += 1;
                "create"
            };
            changed
                .push(json!({"path":path,"action":action,"before":image(old),"after":image(&new)}));
            lines.push_str(&format!(
                "\n              {action:<6}  {path}  {:04o}  {} → {} bytes",
                old.mode, old.bytes, new.bytes
            ));
        }
        if changed.is_empty() {
            return Err(damaged());
        }
        let summary = format!(
            "{} changed · {creates} created · {deletions} deleted · {} unchanged · {} omitted during selection{lines}{held}\n              Selected paths only · no mode changes · no host writes",
            changed.len(),
            self.scope.entries.len() - changed.len(),
            self.scope.inventory.omitted
        );
        let report = json!({
            "schema":"bolt.impact/1","base":self.scope.revision,"candidate":self.revision,
            "contract":self.frozen.as_ref().map(|f|&f.id),"patch_digest":hash_json("bolt.patch/1",&self.patch),
            "changed":changed,"protected":protected,"created":creates,"deleted":deletions,
            "unchanged":self.scope.entries.len()-changed.len(),"mode_changes":0,
            "selection_omissions":self.scope.inventory.omitted,
            "scope":"Selected inputs only. Protected roles use frozen tests and path hints.",
            "host_changes":false
        });
        Ok(Some(Impact { report, summary }))
    }
}

impl Apply {
    pub fn preview(id: String) -> Self {
        Self {
            id,
            preview: true,
            export_only: None,
            revision: None,
        }
    }

    pub fn run(self, state: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        ui.bind(&self.id);
        clock.guard()?;
        let store = Store::open(state, None, false)?;
        let r = store.read(&self.id)?;
        r.basis()?;
        if self.revision.as_ref().is_some_and(|id| id != &r.revision) {
            return Err(Problem::stale(
                "The selected revision differs from the reviewed candidate.",
            ));
        }
        if r.status != Status::Verified || r.patch.is_empty() {
            return Err(Problem::blocked(
                "Publication preflight requires a verified private patch.",
            ));
        }
        if !self.preview && self.export_only.is_none() {
            r.limits.permit(Some(&r.scope.root), &[Right::Publish])?;
            return Err(Problem::blocked(format!(
                "Exclusive checkout access is unavailable. No host changes. Use bh apply {} --preview or bh export {} --out NEW_DIR.",
                r.task, r.task
            )));
        }
        if self.export_only.is_some() {
            r.limits.permit(Some(&r.scope.root), &[Right::Export])?;
        }
        let impact = r.impact()?.ok_or_else(damaged)?;
        let grade = r.grade(false)?;
        let review = store.feedback(&r)?;
        ui.progress("behavior", json!(&grade), &ui::witness(&grade))?;
        ui.diff(&r.patch)?;
        impact.show(ui)?;
        clock.guard()?;
        let (message, info) = if let Some(path) = self.export_only {
            let info = export(
                &r,
                &path,
                Package::Forward {
                    unverified: false,
                    with_undo: true,
                },
                clock,
            )?;
            ("Exported inert patch pair · checkout untouched", Some(info))
        } else {
            // Output may have taken time. Reopen the approved scope at the
            // response boundary. Never upgrade a review note to write access.
            r.current()?;
            clock.guard()?;
            (
                "Preimages match · exclusive access unavailable · checkout untouched",
                None,
            )
        };
        let bytes = info.as_ref().map_or(0, |p| p.undo_bytes);
        let seal = info.as_ref().map(|p| &p.seal);
        let marker = seal.map_or(String::new(), |value| format!("\n  Seal      {value}"));
        let action = review
            .as_ref()
            .and_then(|v| v["action"].as_str())
            .unwrap_or("pending");
        ui.answer(
            &format!("{message} · review {action}{marker}"),
            json!({
                "base":r.scope.revision,"candidate":r.revision,"preimages_match":true,
                "patch_digest":hash_json("bolt.patch/1",&r.patch),"contract_status":r.status,
                "review":review,"exclusive_access":false,"can_apply":false,
                "host_changes":false,"applied":false,"checks_run":0,"exported":bytes>0,
                "undo_bytes":bytes,"verified":false,"seal":seal,"domain":info.map(|p|p.domain)
            }),
        )
    }
}

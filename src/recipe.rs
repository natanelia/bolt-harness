//! Explicitly scoped deterministic operations. The preview is a proposal.
//! The controller still seals, authorizes and checks an approved change.
mod esm;
mod python;
use crate::{
    agent,
    contract::{self, Frozen},
    edit,
    problem::{Problem, Result, Status, hash_json},
    runtime::{Clock, Limits},
    source::{self, Files, Scope},
    ui::Ui,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::path::Path;

const VERSION: &str = "bolt.redirect-import/1";
const MAX_SITES: usize = 4096;

#[derive(Clone, Copy, Debug, Serialize, Deserialize, clap::ValueEnum, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Language {
    Python,
    #[value(alias = "typescript", alias = "javascript")]
    Esm,
}

#[derive(Debug, Clone, clap::Args, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Rule {
    /// Source syntax accepted by this operation.
    #[arg(long, value_enum, default_value = "python")]
    language: Language,
    /// Absolute module name to redirect.
    #[arg(long)]
    old: String,
    /// Replacement module name.
    #[arg(long)]
    new: String,
}
#[derive(clap::Args)]
pub struct Options {
    #[command(flatten)]
    pub rule: Rule,
    /// Confirm the exact digest from a fresh preview.
    #[arg(long, value_name = "DIGEST")]
    pub approve: Option<String>,
    /// Print the complete private diff with the preview.
    #[arg(long, conflicts_with = "approve")]
    diff: bool,
}
#[derive(clap::Subcommand)]
pub enum Operation {
    /// Redirect absolute imports. Preview by default. No provider calls.
    Imports {
        #[command(flatten)]
        scope: crate::Selection,
        #[command(flatten)]
        options: Options,
    },
}
impl Operation {
    pub fn run(self, state: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        let Self::Imports { scope, options } = self;
        let mut request = scope.independent();
        request.intent = "recipe";
        request.goal = format!(
            "Redirect {} to {} at the reviewed imports",
            options.rule.old, options.rule.new
        );
        request.recipe = Some(options);
        agent::run(request, state, clock, ui)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    pub matcher: String,
    pub rule: Rule,
    pub approval: String,
    pub sites: usize,
    pub files: usize,
    pub site_digest: String,
    pub candidate: String,
}

#[derive(Debug, Serialize)]
struct Hit {
    at: usize,
    line: usize,
}
#[derive(Default)]
struct Matches {
    hits: Vec<Hit>,
}
impl Matches {
    fn push(&mut self, hit: Hit) -> std::result::Result<(), &'static str> {
        if self.hits.len() == MAX_SITES {
            return Err("too many matches");
        }
        self.hits.push(hit);
        Ok(())
    }
}
#[derive(Debug, Serialize)]
struct Sites {
    path: String,
    hits: Vec<Hit>,
}
#[derive(Default)]
struct Selection {
    changes: Vec<Sites>,
    sites: usize,
    near: usize,
    protected: Vec<String>,
    unsupported: Vec<Value>,
}
impl Rule {
    fn validate(&self) -> Result<()> {
        let valid = |name: &str| {
            name.len() <= 160
                && match self.language {
                    Language::Python => python::valid(name),
                    Language::Esm => esm::valid(name),
                }
        };
        if !valid(&self.old) || !valid(&self.new) || self.old == self.new {
            return Err(Problem::blocked(
                "Choose two distinct, supported absolute module names.",
            ));
        }
        Ok(())
    }

    fn select(&self, scope: &Scope, base: &Files) -> Result<Selection> {
        self.validate()?;
        let mut selection = Selection::default();
        for (path, body) in base {
            let relevant = match self.language {
                Language::Python => path.ends_with(".py"),
                Language::Esm => matches!(
                    path.rsplit_once('.').map(|(_, ext)| ext),
                    Some("ts" | "tsx" | "js" | "jsx" | "mts" | "cts" | "mjs" | "cjs")
                ),
            };
            if !relevant {
                continue;
            }
            let occurrences = body.matches(&self.old).count();
            if occurrences == 0 {
                continue;
            }
            let header = String::from_utf8_lossy(&body.as_bytes()[..body.len().min(4096)])
                .to_ascii_lowercase();
            let generated = [
                "do not edit",
                "@generated",
                "auto-generated",
                "automatically generated",
            ]
            .iter()
            .any(|mark| header.contains(mark));
            if !scope.entries[path].editable()
                || generated
                || [".d.ts", ".d.mts", ".d.cts"]
                    .iter()
                    .any(|ext| path.ends_with(ext))
            {
                selection.protected.push(path.clone());
                continue;
            }
            let parsed = match self.language {
                Language::Python => python::scan(body, self),
                Language::Esm if path.ends_with("sx") => {
                    Err("JSX grammar requires a different matcher")
                }
                Language::Esm => esm::scan(body, self),
            };
            match parsed {
                Ok(matches) => {
                    selection.near += occurrences.saturating_sub(matches.hits.len());
                    if matches.hits.is_empty() {
                        continue;
                    }
                    selection.sites += matches.hits.len();
                    if selection.sites > MAX_SITES {
                        return Err(Problem::exhausted(
                            "More than 4,096 import sites. Narrow the operation.",
                        ));
                    }
                    selection.changes.push(Sites {
                        path: path.clone(),
                        hits: matches.hits,
                    });
                }
                Err(reason) => selection
                    .unsupported
                    .push(json!({"path":path,"reason":reason})),
            }
        }
        Ok(selection)
    }
    fn binding(&self, controls: &Controls<'_>, selection: &Selection, candidate: &str) -> Binding {
        let site_digest = hash_json("bolt.import-sites/1", &selection.changes);
        let approval = hash_json(
            "bolt.import-approval/1",
            &(VERSION, self, controls, &site_digest, candidate),
        );
        Binding {
            matcher: VERSION.into(),
            rule: self.clone(),
            approval,
            sites: selection.sites,
            files: selection.changes.len(),
            site_digest,
            candidate: candidate.into(),
        }
    }
}

// Exact account-independent scope including the frozen verifier and all
// supplied limits. The reviewed request cannot silently switch contracts.
#[derive(Serialize)]
struct Controls<'a> {
    scope: &'a Scope,
    contract: &'a Frozen,
    limits: &'a Limits,
    checker: String,
}
fn inconsistent() -> Problem {
    Problem::recovery(
        "The exact operation or its complete edit set no longer matches the sealed revision.",
    )
}

impl Binding {
    // Re-enumerate the complete base. Compare the two byte streams around
    // each permitted module, including everything after the last site.
    pub fn verify(
        &self,
        receipt: &crate::store::Receipt,
        base: &Files,
        after: &Files,
    ) -> Result<()> {
        let controls = Controls {
            scope: &receipt.scope,
            contract: receipt.frozen.as_ref().ok_or_else(inconsistent)?,
            limits: &receipt.limits,
            checker: contract::checker_id(),
        };
        let selected = self.rule.select(&receipt.scope, base)?;
        if !selected.unsupported.is_empty()
            || selected.sites == 0
            || self.rule.binding(&controls, &selected, &receipt.revision) != *self
            || after.len() != base.len()
            || receipt.intent != "recipe"
            || receipt.provider != "none"
            || receipt.usage.decisions != 0
        {
            return Err(inconsistent());
        }
        let mut sites = selected.changes.iter().peekable();
        for (path, old) in base {
            let new = after.get(path).ok_or_else(inconsistent)?;
            let mut before = 0;
            let mut rest = new.as_ref();
            if sites.peek().is_some_and(|s| s.path == *path) {
                for hit in &sites.next().unwrap().hits {
                    let head = old.get(before..hit.at).ok_or_else(inconsistent)?;
                    rest = rest
                        .strip_prefix(head)
                        .and_then(|s| s.strip_prefix(&self.rule.new))
                        .ok_or_else(inconsistent)?;
                    if !old[hit.at..].starts_with(&self.rule.old) {
                        return Err(inconsistent());
                    }
                    before = hit.at + self.rule.old.len();
                }
            }
            if rest != &old[before..] {
                return Err(inconsistent());
            }
        }
        if sites.next().is_some() {
            return Err(inconsistent());
        }
        Ok(())
    }
}

pub enum Resolution {
    Preview(Status),
    Apply(Box<Binding>, String),
}
impl Options {
    pub fn resolve(
        &self,
        scope: &Scope,
        base: &source::Original,
        contract: &Frozen,
        limits: &Limits,
        ui: &mut Ui,
        clock: &Clock,
    ) -> Result<Resolution> {
        let selected = self.rule.select(scope, base)?;
        let mut proposal = None;
        if selected.unsupported.is_empty() && selected.sites > 0 {
            let mut files: Files = (**base).clone();
            let mut total = files.values().map(|body| body.len()).sum::<usize>();
            for change in &selected.changes {
                clock.guard()?;
                let original = &base[&change.path];
                let new_len = original.len() + self.rule.new.len() * change.hits.len()
                    - self.rule.old.len() * change.hits.len();
                total = total - original.len() + new_len;
                if new_len > source::FILE_CAP || total > source::TREE_CAP {
                    return Err(Problem::exhausted(
                        "The expanded operation exceeds the source budget.",
                    ));
                }
                let mut body = String::with_capacity(new_len);
                let mut cursor = 0;
                for hit in &change.hits {
                    if !original[hit.at..].starts_with(&self.rule.old) {
                        return Err(inconsistent());
                    }
                    body.push_str(&original[cursor..hit.at]);
                    body.push_str(&self.rule.new);
                    cursor = hit.at + self.rule.old.len();
                }
                body.push_str(&original[cursor..]);
                files.insert(change.path.clone(), body.into());
            }
            let id = scope.private_id(&files, base)?;
            let controls = Controls {
                scope,
                contract,
                limits,
                checker: contract::checker_id(),
            };
            let binding = self.rule.binding(&controls, &selected, &id);
            let patch = edit::diff(scope, base, &files)?;
            if edit::apply(scope, base, &patch)? != files {
                return Err(inconsistent());
            }
            proposal = Some((binding, patch));
        }
        scope.guard(base)?;
        contract.current(base)?;
        limits.permit(
            Some(&scope.root),
            &[crate::policy::Right::Read, crate::policy::Right::Edit],
        )?;
        clock.guard()?;
        if let Some(token) = &self.approve {
            let (binding,patch)=proposal.filter(|(binding,_)|binding.approval==*token)
                .ok_or_else(||Problem::stale("The approved import set, base, contract, policy or limits changed. Preview again."))?;
            return Ok(Resolution::Apply(Box::new(binding), patch));
        }
        let examples = selected
            .changes
            .iter()
            .flat_map(|s| {
                s.hits
                    .iter()
                    .map(|hit| json!({"path":s.path,"line":hit.line,"offset":hit.at}))
            })
            .take(12)
            .collect::<Vec<_>>();
        let mut text = format!(
            "Preview · {} → {} · {} imports in {} files\n  {} protected files · {} other occurrences · {} unsupported files",
            self.rule.old,
            self.rule.new,
            selected.sites,
            selected.changes.len(),
            selected.protected.len(),
            selected.near,
            selected.unsupported.len()
        );
        for site in &examples {
            text.push_str(&format!(
                "\n  {} · line {}",
                site["path"].as_str().unwrap_or_default(),
                site["line"]
            ));
        }
        for item in &selected.unsupported {
            text.push_str(&format!(
                "\n  {} · {}",
                item["path"].as_str().unwrap_or_default(),
                item["reason"].as_str().unwrap_or_default()
            ));
        }
        for item in &selected.protected {
            text.push_str(&format!("\n  Preserved · {item}"));
        }
        if let Some((binding, patch)) = &proposal {
            if self.diff {
                ui.diff(patch)?;
            }
            text.push_str(&format!(
                "\n  {} patch bytes · preview only\n  Repeat without --diff and add --approve {}",
                patch.len(),
                binding.approval
            ));
        } else {
            text.push_str("\n  No approval issued. No changes or checks.");
        }
        let status = if selected.unsupported.is_empty() {
            Status::Answered
        } else {
            Status::Blocked
        };
        let result = json!({"schema":"bolt.recipe-preview/1","matcher":VERSION,"rule":self.rule,"base":scope.revision,
            "contract":contract.id,"inventory":scope.inventory,"scope":scope.paths(),"sites":selected.sites,
            "files":selected.changes.len(),"examples":examples,"other_occurrences":selected.near,
            "protected":selected.protected,"unsupported":selected.unsupported,"provider_calls":0,"executed":false,
            "approval":proposal.as_ref().map(|(b,_)|&b.approval),"candidate":proposal.as_ref().map(|(b,_)|&b.candidate),
            "patch_bytes":proposal.as_ref().map(|(_,p)|p.len())});
        Ok(Resolution::Preview(ui.report(status, &text, result)?))
    }
}

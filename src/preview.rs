//! Pure, portable inspection of a supported finite predicate.
//! A preview is advisory. It cannot produce a receipt, proof, task, or grant.
use crate::{
    checker::{Language, VERSION},
    edits::{self, PredicateTable},
    problem::{Problem, Result},
    source::{Manifest, Snapshot, patch_view},
};
use clap::{Args, ValueEnum};
use serde::Serialize;
use std::path::PathBuf;

#[derive(Clone, Copy, Debug, Default, ValueEnum, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum Example {
    #[default]
    Correct,
    ClearAll,
    BothRemoved,
}
impl Example {
    fn text(self, lang: Language) -> &'static str {
        match self {
            Self::Correct => lang.correct_patch(),
            Self::ClearAll => lang.wrong_patch(),
            Self::BothRemoved => lang.both_removed_patch(),
        }
    }
}

#[derive(Args)]
pub struct Request {
    /// Inspect a working fixture. Defaults to a bundled, read-only example.
    #[arg(long)]
    pub base: Option<PathBuf>,
    /// Select a graph file. Defaults to Python for the built-in example.
    #[arg(long, value_enum)]
    pub language: Option<Language>,
    /// Preview an exact unified diff, without executing or exporting it.
    #[arg(long, conflicts_with = "example")]
    pub patch: Option<PathBuf>,
    /// Choose a bundled change when no patch is supplied.
    #[arg(long, value_enum)]
    pub example: Option<Example>,
    /// Frozen contract ID.
    #[arg(long,default_value=crate::checker::NAME,value_parser=[crate::checker::NAME])]
    contract: String,
}

#[derive(Serialize)]
pub struct Row {
    pub edge: &'static str,
    pub removed: &'static str,
    pub expected: &'static str,
    pub predicted: &'static str,
}

#[derive(Serialize)]
pub struct Preview {
    schema: &'static str,
    contract: &'static str,
    pub language: Language,
    pub base: Manifest,
    pub candidate: Manifest,
    pub patch: String,
    pub example: Option<Example>,
    pub line_endings: &'static str,
    pub rows: [Row; 4],
    pub after_removing_b: Vec<&'static str>,
    pub if_nothing_removed: Vec<&'static str>,
    pub disagreements: usize,
    pub scope: &'static str,
    verification: &'static str,
    checks_run: u8,
    model_calls: u8,
    host_changes: [(); 0],
    metered_microusd: u64,
}

fn predict(rule: PredicateTable, remove_b: bool) -> Vec<&'static str> {
    [
        ("AB", false, true),
        ("AC", false, false),
        ("BA", true, false),
    ]
    .into_iter()
    .filter_map(|(name, from, to)| rule.keeps(remove_b && from, remove_b && to).then_some(name))
    .collect()
}

fn rows(rule: PredicateTable) -> [Row; 4] {
    [
        ("AC", "neither", false, false),
        ("AB", "destination", false, true),
        ("BA", "origin", true, false),
        ("BB", "both", true, true),
    ]
    .map(|(edge, removed, from, to)| Row {
        edge,
        removed,
        expected: if from || to { "remove" } else { "keep" },
        predicted: if rule.keeps(from, to) {
            "keep"
        } else {
            "remove"
        },
    })
}

pub fn inspect(req: &Request) -> Result<Preview> {
    let base = match &req.base {
        Some(path) => Snapshot::capture(path, req.language)?,
        None => Snapshot::bundled(req.language.unwrap_or_default()),
    };
    let lang = base.language;
    let crlf = base.source.contains('\r');
    let view = req.patch.as_deref().map(patch_view).transpose()?;
    let example = view.is_none().then(|| req.example.unwrap_or_default());
    let after = if let Some(supplied) = &view {
        edits::apply_patch(lang, &base.source, &supplied.source)?
    } else {
        // The fixture is a known exact preimage. Convert only our own bundled
        // example to the selected line endings. External bytes stay literal.
        let sample = req.example.unwrap_or_default().text(lang);
        let result = edits::apply_patch(lang, lang.source(), sample)?;
        if crlf {
            result.replace('\n', "\r\n")
        } else {
            result
        }
    };
    let rule = edits::inspect_predicate(lang, &after)?;
    let rows = rows(rule);
    let disagreements = rows.iter().filter(|r| r.expected != r.predicted).count();
    let patch = edits::canonical(lang, &base.source, &after);
    if edits::apply_patch(lang, &base.source, &patch)? != after {
        return Err(Problem::blocked(
            "The preview did not preserve the exact patch bytes.",
        ));
    }
    let candidate = base.candidate(&after);
    if let Some(path) = req.patch.as_deref()
        && patch_view(path).ok().as_ref() != view.as_ref()
    {
        return Err(Problem::stale("The patch file changed during preview."));
    }
    base.revalidate()?;
    Ok(Preview {
        schema: "bolt.preview/1",
        contract: VERSION,
        language: lang,
        base: base.manifest,
        candidate,
        patch,
        example,
        line_endings: if crlf { "CRLF" } else { "LF" },
        rows,
        after_removing_b: predict(rule, true),
        if_nothing_removed: predict(rule, false),
        disagreements,
        scope: "Static endpoint membership only. Runtime behavior and preservation of previous inputs remain unchecked.",
        verification: "not_run",
        checks_run: 0,
        model_calls: 0,
        host_changes: [],
        metered_microusd: 0,
    })
}

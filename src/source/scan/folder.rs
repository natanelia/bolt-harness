//! Bounded content lookups outside a project's ordinary grant. A search has
//! no edit or execution handles. A model must still open its chosen files.
//! The private layer affects matches only. A retained comparison covers all
//! eligible originals, including those with zero hits.
use super::*;
use crate::store::trust::Access;
use std::collections::HashMap;

#[derive(Default)]
pub(crate) struct Drafts<'a>(HashMap<FileHash, (&'a Path, &'a str)>);

impl<'a> Drafts<'a> {
    pub(crate) fn add(&mut self, entry: &Entry, path: &'a Path, text: &'a str) -> Result<()> {
        if self.0.insert(entry.id, (path, text)).is_some() {
            return Err(Problem::blocked("Ambiguous private search input."));
        }
        Ok(())
    }
}

// A local request searches the disk. Only the model's search can have
// an overlay, and that search always takes the original serial path.
#[derive(Clone, Copy)]
pub(crate) enum View<'a> {
    Local { parallel: bool },
    Agent(&'a Drafts<'a>),
}

impl View<'_> {
    fn parallel(self) -> bool {
        matches!(self, Self::Local { parallel: true })
    }
}

pub(super) struct Search<'a> {
    pub(super) folder: across::Folder<'a>,
    view: View<'a>,
}

impl<'a> Search<'a> {
    pub(super) fn bind(path: &'a Path, state: &'a Path, view: View<'a>) -> Result<Self> {
        Ok(Self {
            folder: across::Folder::bind(path, state)?,
            view,
        })
    }

    #[cfg(all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ))]
    pub(super) fn workers_allowed(&self) -> bool {
        self.view.parallel()
    }
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) struct Proof {
    pub(crate) path: PathBuf,
    // Bind the root and every eligible on-disk preimage. A draft's generation
    // is separate, just as it is for an inspected line.
    revision: [u8; 32],
}

impl Proof {
    pub(crate) fn check(&self, access: &Access, clock: &Clock) -> Result<()> {
        if !self.compare(access, clock, true, false)?.quiet {
            self.compare(access, clock, false, false)?;
        }
        Ok(())
    }

    fn compare(
        &self,
        access: &Access,
        clock: &Clock,
        watch: bool,
        parallel: bool,
    ) -> Result<Findings> {
        let current = visit(
            access,
            clock,
            &self.path,
            &[],
            View::Local { parallel },
            watch,
        )?;
        if current.revision != self.revision {
            return Err(Problem::stale(
                "The searched folder changed. Start a fresh search.",
            ));
        }
        Ok(current)
    }
}

impl Scan<'_> {
    pub(super) fn folder_file(
        &mut self,
        scope: &Search<'_>,
        dir: &Dir,
        name: &str,
        path: &str,
    ) -> Result<()> {
        let (mut file, meta) = checked_leaf(dir, name, FILE_CAP)?;
        scope.folder.file(&meta)?;
        self.bytes += meta.len();
        if self.bytes > MAX_TOTAL {
            return Err(Problem::exhausted("Folder search exceeds 4 GiB."));
        }
        self.files += 1;
        self.mark(b'f', path, &meta);
        self.tree.update(meta.len().to_le_bytes());
        // One reusable page can hold every permitted private source.
        if self.buffer.is_empty() {
            self.buffer = vec![0; FILE_CAP].into_boxed_slice();
        }
        let bytes = &mut self.buffer[..meta.len() as usize];
        checked_read(dir, name, FILE_CAP, &mut file, &meta, |handle, _| {
            self.clock.guard()?;
            handle
                .read_exact(bytes)
                .map_err(|e| Problem::io("Cannot read source file", e))
        })?;
        self.tree.update(&*bytes);
        if !self.verify {
            let mut text = source_text(bytes, true)?;
            safe_text(text)?;
            if let View::Agent(overlay) = scope.view
                && !overlay.0.is_empty()
                && let Some((expected, draft)) =
                    overlay.0.get(&file_identity(meta.dev(), meta.ino()))
            {
                if scope.folder.root.join(path) != *expected {
                    return Err(stale_source());
                }
                safe_text(draft)?;
                text = draft;
            }
            for p in &mut self.patterns {
                p.next = 0;
                p.scan(path, 0, 1, text, text.len());
            }
        }
        Ok(())
    }
}

#[derive(serde::Serialize)]
struct Hits {
    query: String,
    matches: u64,
    truncated: bool,
    hits: Vec<Value>,
}

pub(crate) struct Findings {
    quiet: bool,
    parallel: Option<[usize; 2]>,
    revision: [u8; 32],
    files: usize,
    omitted: usize,
    bytes: u64,
    results: Vec<Hits>,
}

impl Findings {
    pub(crate) fn value(&self, name: &str) -> Value {
        json!({"folder":name, "files":self.files, "omitted":self.omitted, "source_bytes":self.bytes,
               "results":self.results, "scope":"eligible source only, hit paths relative to folder"})
    }

    pub(crate) fn local(&self, name: &str, ui: &mut Ui) -> Result<Status> {
        use std::fmt::Write;
        let plural = |n| if n == 1 { "file" } else { "files" };
        let mut text = format!(
            "Local · {name} · {} {} · {} omitted · disk",
            self.files,
            plural(self.files),
            self.omitted
        );
        if let Some([searched, checked]) = self.parallel {
            if searched == 0 && checked == 0 {
                text.push_str("\nStandard reader · parallel groups unavailable");
            } else {
                write!(
                    text,
                    "\nParallel · {searched} files searched · {checked} rechecked"
                )
                .unwrap();
            }
        }
        for row in &self.results {
            let label = if row.matches == 1 { "match" } else { "matches" };
            write!(text, "\n{} · {} {label}", row.query, row.matches).unwrap();
            for hit in &row.hits {
                write!(
                    text,
                    "\n  {}:{}  {}",
                    hit["path"].as_str().unwrap(),
                    hit["line"],
                    hit["excerpt"].as_str().unwrap()
                )
                .unwrap();
            }
            if row.truncated {
                write!(text, "\n  Showing the first {HITS} matches.").unwrap();
            }
        }
        ui.answer(
            &text,
            if ui.json {
                self.value(name)
            } else {
                Value::Null
            },
        )
    }
}

fn visit(
    access: &Access,
    clock: &Clock,
    path: &Path,
    queries: &[String],
    view: View<'_>,
    watch: bool,
) -> Result<Findings> {
    crate::sandbox::check(access, clock)?;
    let scope = Search::bind(path, access.private_state(), view)?;
    let mut scan = scanner(clock, queries, None)?;
    if view.parallel() {
        scan.enable_readers()?;
    }
    scan.input = Input::Folder(&scope);
    scan.verify = queries.is_empty();
    if watch {
        scan.activity = activity::Activity::begin();
    }
    scan.tree.update(b"bolt.sandbox.tree/2");
    // The controller checks the grant again on every visit. The digest
    // additionally stops a comparison from crossing a fresh approval.
    let grant = access
        .token()
        .ok_or_else(|| Problem::blocked("Missing sandbox grant."))?;
    scan.tree.update((grant.len() as u64).to_le_bytes());
    scan.tree.update(grant);
    scan.directory(scope.folder.dir(), ".", NAMES_BUDGET)?;
    scan.tree.update((scan.omitted as u64).to_le_bytes());
    scope.folder.current()?;
    crate::sandbox::check(access, clock)?;
    let results = scan
        .patterns
        .into_iter()
        .map(|p| Hits {
            query: p.query.into(),
            matches: p.matches,
            truncated: p.matches > p.hits.len() as u64,
            hits: p.hits,
        })
        .collect();
    Ok(Findings {
        quiet: scan.activity.quiet(),
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        parallel: scan.parallel,
        #[cfg(not(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        )))]
        parallel: None,
        revision: scan.tree.finalize().into(),
        files: scan.files,
        omitted: scan.omitted,
        bytes: scan.bytes,
        results,
    })
}

pub(crate) fn find(
    access: &Access,
    clock: &Clock,
    name: &str,
    queries: &[String],
    view: View<'_>,
    previous: &[Proof],
) -> Result<(Proof, Findings)> {
    crate::sandbox::check(access, clock)?;
    if !(1..=4).contains(&queries.len()) {
        return Err(Problem::blocked("Search for one to four literals."));
    }
    let path = across::resolve(&access.project, access.private_state(), name)?;
    let same_folder = previous.iter().any(|p| p.path == path);
    let mut result = visit(access, clock, &path, queries, view, same_folder)?;
    let proof = Proof {
        path,
        revision: result.revision,
    };
    // Only a full new walk can match an earlier complete comparison.
    // Results always come from the new bytes and current private drafts.
    // Nothing about the earlier query, excerpts or grant can be reused.
    if !result.quiet || !previous.contains(&proof) {
        let comparison = proof.compare(access, clock, false, view.parallel())?;
        if let (Some(counts), Some(checked)) = (&mut result.parallel, comparison.parallel) {
            counts[1] = checked[1];
        }
    }
    Ok((proof, result))
}

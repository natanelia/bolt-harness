//! Discover eligible source names without opening any project file for content.
//! The digest covers names and object identities, never source bytes. Its type
//! and domain are separate from a content pin.
use super::{
    Answer, Approval, Args, Clock, Cursor, Globs, Lookup, Path, PathBuf, Problem, Result, Scan,
    Status, Ui, json, scanner,
};

const PAGE: usize = 32;
const PAGE_BYTES: usize = 32 * 1024;

#[derive(Args)]
pub struct FileList {
    #[arg(long, default_value = ".")]
    base: PathBuf,
    /// Approved code directory. Use . to inspect names in the project root.
    #[arg(long)]
    context: String,
    /// Include matching names or project-relative paths. Repeat for a union.
    #[arg(long = "glob", value_name = "PATTERN")]
    globs: Vec<String>,
    /// Maximum paths to return (1–256). Each page is also limited to 32 KiB of names.
    #[arg(long,default_value_t=32,value_parser=clap::value_parser!(u16).range(1..=256))]
    limit: u16,
    /// Zero-based page offset. Requires the previous path-list revision.
    #[arg(long,requires="expected_revision",value_parser=clap::value_parser!(u32).range(0..=250000))]
    offset: Option<u32>,
    /// Require this exact path-list identity. Does not identify file contents.
    #[arg(long)]
    expected_revision: Option<String>,
}

pub(super) struct Paths {
    offset: usize,
    limit: usize,
    names: Vec<String>,
    bytes: usize,
}

impl Paths {
    fn new(offset: usize, limit: usize) -> Self {
        Self {
            offset,
            limit,
            names: Vec::new(),
            bytes: 0,
        }
    }

    pub(super) fn visit(&mut self, index: usize, path: &str) {
        // Keep a contiguous prefix. After a long name fills the page, a
        // shorter name later in the walk cannot jump ahead of it.
        if index == self.offset + self.names.len()
            && self.names.len() < self.limit
            && self.bytes + path.len() <= PAGE_BYTES
        {
            self.bytes += path.len();
            self.names.push(path.to_owned());
        }
    }

    pub(super) fn render(
        self,
        scan: &Scan<'_>,
        path: &str,
        revision: String,
        observed: u64,
        ui: &mut Ui,
    ) -> Result<Answer> {
        if self.offset > scan.files {
            return Err(Problem::partial(
                "Requested offset is past the end of the path list.",
            ));
        }
        let next = self.offset + self.names.len();
        let cursor = (next < scan.files).then(|| Cursor::Paths {
            path: path.to_owned(),
            revision: revision.clone(),
            offset: next,
        });
        let mut text = format!(
            "{} matching files · {} omitted · names only · contents unchecked",
            scan.files, scan.omitted
        );
        for name in &self.names {
            text.push_str("\n  ");
            text.push_str(name);
        }
        text.push_str(&format!("\n  Path revision  {revision}"));
        if cursor.is_some() {
            text.push_str(&format!("\n  Next offset    {next}"));
        }
        let result = json!({"schema":"bolt.files/1","scope":path,"globs":scan.globs,"revision":revision,
            "view":"names and identities, rechecked","files":scan.files,"omitted":scan.omitted,
            "paths":self.names,"path_bytes":self.bytes,"offset":self.offset,"next_offset":next,"more":cursor.is_some(),
            "observed_us":observed,"recheck_us":scan.clock.elapsed().saturating_sub(observed),
            "source_bytes":0,"contents_checked":false,"host_changes":false,"model_calls":0});
        Ok(Answer {
            status: ui.answer(&text, result)?,
            cursor,
            scan: None,
        })
    }
}

impl FileList {
    pub fn execute(self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        let mut scan = scanner(clock, &[], None)?;
        scan.globs = Globs::new(&self.globs)?;
        scan.paths = Some(Paths::new(
            self.offset.unwrap_or_default() as usize,
            self.limit as usize,
        ));
        scan.run(
            &self.base,
            &self.context,
            true,
            super::Comparison::Fresh(self.expected_revision.as_deref()),
            ui,
        )
        .map(|r| r.status)
    }
}

impl Lookup {
    pub fn is_listing(&self) -> bool {
        matches!(self, Self::Files | Self::More(Cursor::Paths { .. }))
    }

    pub fn listing(
        &self,
        base: &Path,
        grant: &Approval,
        ui: &mut Ui,
        clock: &Clock,
    ) -> Result<Answer> {
        let grants = grant.summary();
        let [("read tree", path)] = grants.as_slice() else {
            return Err(Problem::blocked(
                "Use /files with a single /context or /scope directory.",
            ));
        };
        let (offset, expected) = match self {
            Self::Files => (0, None),
            Self::More(Cursor::Paths {
                path: previous,
                offset,
                revision,
            }) if previous == path => (*offset, Some(revision.as_str())),
            _ => {
                return Err(Problem::stale(
                    "Path selection changed. Start a fresh /files.",
                ));
            }
        };
        let mut scan = scanner(clock, &[], None)?;
        scan.globs = Globs::new(&grant.globs)?;
        scan.paths = Some(Paths::new(offset, PAGE));
        scan.run(base, path, true, super::Comparison::Fresh(expected), ui)
    }
}

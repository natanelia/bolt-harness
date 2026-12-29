//! Bounded local investigation. No index, model, journal or project code.
//! Each selected file is screened while being searched. A second, independent
//! walk reopens every input and compares content and membership before release.
mod activity;
pub(crate) mod folder;
mod lines;
mod matches;
use matches::Input;
mod paths;
mod pins;
#[cfg(all(
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64"
))]
mod readers;
use super::glob::Globs;
use super::*;
use crate::{
    edit::validate_literal,
    problem::{Status, short},
    runtime::Clock,
    ui::Ui,
};
use clap::Args;
use lines::Lines;
use listing::{Kind, Listing};
use memchr::{memchr_iter, memmem::Finder};
pub use paths::FileList;
pub use pins::{Pin, Pins};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const CHAT_PAGE: usize = 12 * 1024;
const PAGE: usize = 64 * 1024;
const LOOKAHEAD: usize = 256;

// Large standalone files cannot enter a private edit scope. Keep the exact
// v1 identity for every pinnable input, all trees and names-only listings.
const LARGE_FILE: u64 = 1024 * 1024;
const LARGE_SCHEME: &str = "bolt.live-file/2";
const _: () = assert!(LARGE_FILE > FILE_CAP as u64);
const MAX_FILE: usize = 1024 * 1024 * 1024;
const MAX_TOTAL: u64 = 4 * 1024 * 1024 * 1024;
const MAX_ENTRIES: usize = 250_000;
const NAMES_BUDGET: usize = 1024 * 1024;
const HITS: usize = 8;

#[derive(Args)]
pub struct Search {
    /// Case-sensitive, single-line literals. Each result has an independent count.
    #[arg(value_name="LITERAL",num_args=1..=8,required=true)]
    queries: Vec<String>,
    #[arg(long, default_value = ".")]
    base: PathBuf,
    /// One approved code directory. Use . to select the project root.
    #[arg(long, required_unless_present = "read", conflicts_with = "read")]
    context: Option<String>,
    /// Try concurrent reads on Linux x86-64. Requires --context . and a flat
    /// root of at least 4,096 small files. Uses extra CPU. Falls back to serial.
    #[arg(long, requires = "context")]
    parallel: bool,
    /// Navigate a live project in one screened pass. No revision or evidence for edits.
    /// Tries concurrent readers on eligible Linux roots. Requires --context .
    #[arg(long, requires = "context", conflicts_with = "expected_revision")]
    live: bool,
    /// Limit --context to matching filenames or project-relative paths. Repeat for a union.
    #[arg(long = "glob", value_name = "PATTERN", requires = "context")]
    globs: Vec<String>,
    /// Search one exact regular source file.
    #[arg(long)]
    read: Option<String>,
    /// Require the full rechecked selection revision from an earlier search or read.
    #[arg(long)]
    expected_revision: Option<String>,
}

#[derive(Args)]
pub struct ReadPage {
    /// Approved relative source path.
    path: String,
    #[arg(long, default_value = ".")]
    base: PathBuf,
    /// First byte, starting at zero. Must be a UTF-8 boundary.
    #[arg(long, conflicts_with = "line")]
    offset: Option<u64>,
    /// First line, starting at one.
    #[arg(long,value_parser=clap::value_parser!(u64).range(1..))]
    line: Option<u64>,
    /// Requested lines in order. Up to eight disjoint inclusive ranges, e.g. 7,20-24.
    #[arg(long, value_name="RANGES", conflicts_with_all=["line","offset"])]
    lines: Option<String>,
    /// Maximum bytes per page or across all requested ranges.
    #[arg(long,default_value_t=12288,value_parser=clap::value_parser!(u32).range(4..=32768))]
    bytes: u32,
    /// Require the full rechecked file revision from an earlier read or single-file search.
    #[arg(long)]
    expected_revision: Option<String>,
}

struct Pattern<'a> {
    query: &'a str,
    finder: Finder<'a>,
    matches: u64,
    next: usize,
    hits: Vec<Value>,
}

/// A single in-memory continuation. It confers no read permission.
pub enum Cursor {
    Page(PageCursor),
    Paths(PathCursor),
}

/// A names-only cursor cannot serve as evidence about file contents.
pub struct PathCursor {
    path: String,
    revision: String,
    offset: usize,
    policy: Option<String>,
}

/// Retained only between terminal lookups. A supplied pin has no constructor
/// for this type. The comparison covers the entire input, never old hits.
pub struct Observation {
    lines: Option<String>,
    pin: Pin,
    // Keep a single tree comparison across intervening member views.
    // Never keep hits, text or a usable selection from the earlier search.
    tree: Option<Box<Pin>>,
    policy: Option<String>,
}

impl Observation {
    pub fn pin(&self) -> &Pin {
        &self.pin
    }

    pub(crate) fn after_view(&mut self, prior: Option<Self>) {
        let Some(previous) = prior else { return };
        if self.pin.directory || previous.policy != self.policy {
            return;
        }
        let tree = if previous.pin.directory {
            Some(Box::new(previous.pin))
        } else {
            previous.tree
        };
        self.tree = tree.filter(|p| selection::member(&p.path, &self.pin.path));
    }

    fn matches(&self, scan: &Scan<'_>, path: &str, directory: bool, revision: &str) -> bool {
        let pin = if directory {
            self.tree.as_deref().unwrap_or(&self.pin)
        } else {
            &self.pin
        };
        self.policy == scan.clock.limits.policy_id
            && scan.paths.is_none()
            && scan.input.live()
            && pin.path == path
            && pin.directory == directory
            && pin.revision == revision
    }
}

/// Only a successful observation can return this value. A CLI revision,
/// a directory page and a private selection are never a live observation.
pub struct PageCursor {
    path: String,
    revision: String,
    offset: usize,
    origin: Origin,
}

enum Origin {
    Sealed,
    Live { policy: Option<String> },
}

enum Comparison<'a> {
    Fresh(Option<&'a str>),
    Previous(&'a PageCursor),
    Names(&'a PathCursor),
    Recent(&'a Observation),
}

impl<'a> Comparison<'a> {
    fn revision(&self, scan: &Scan<'_>, path: &str, directory: bool) -> Result<Option<&'a str>> {
        match self {
            Self::Fresh(requested) => Ok(*requested),
            // A new independent lookup may observe a changed version.
            // A pagination request must stay on the original revision.
            Self::Recent(_) => Ok(None),
            Self::Names(page)
                if directory
                    && path == page.path
                    && scan.patterns.is_empty()
                    && scan.output.is_none()
                    && scan.input.live()
                    && page.policy == scan.clock.limits.policy_id
                    && scan
                        .paths
                        .as_ref()
                        .is_some_and(|names| names.offset == page.offset) =>
            {
                Ok(Some(&page.revision))
            }
            Self::Names(_) => Err(Problem::stale(
                "The path selection or policy changed. Start a fresh /files.",
            )),
            Self::Previous(page)
                if !directory
                    && path == page.path
                    && scan.patterns.is_empty()
                    && scan.paths.is_none()
                    && scan.input.live()
                    && matches!(&scan.output, Some(Window::Page(view)) if view.start == Some(page.offset))
                    && matches!(&page.origin, Origin::Live{policy} if *policy == scan.clock.limits.policy_id) =>
            {
                Ok(Some(&page.revision))
            }
            Self::Previous(_) => Err(Problem::stale(
                "The live page selection or policy changed. Start a fresh /view.",
            )),
        }
    }
}

pub enum Lookup {
    Files,
    Find {
        queries: Vec<String>,
        parallel: bool,
        live: bool,
    },
    View(String),
    More(Cursor),
}

pub struct Answer {
    pub status: Status,
    pub cursor: Option<Cursor>,
    pub scan: Option<Observation>,
}

pub struct Page {
    pub text: String,
    pub value: Value,
    pub cursor: Option<Cursor>,
}

enum Window {
    Page(Slice),
    Exact(Lines),
}

impl Window {
    fn collect(
        &mut self,
        offset: usize,
        line: u64,
        through: u64,
        text: &str,
        last: bool,
    ) -> Result<()> {
        match self {
            Self::Page(slice) => slice.collect(offset, line, text),
            Self::Exact(lines) => {
                lines.collect(offset, line, through, text, last);
                Ok(())
            }
        }
    }

    fn page(&self, path: &str, bytes: usize, revision: &str) -> Result<Page> {
        match self {
            Self::Page(slice) => slice.page(path, bytes, revision),
            Self::Exact(lines) => lines.page(path),
        }
    }

    fn needs_lines(&self) -> bool {
        match self {
            Self::Page(slice) => !slice.found,
            Self::Exact(lines) => lines.pending(),
        }
    }
}

struct Slice {
    start: Option<usize>,
    line: Option<u64>,
    bytes: usize,
    text: String,
    found: bool,
}

fn newlines(s: &str) -> u64 {
    memchr_iter(b'\n', s.as_bytes()).count() as u64
}

// At most three bytes can be an incomplete UTF-8 suffix. Test that
// suffix first. Calling from_utf8 on the whole page before trimming it
// would validate every previous byte twice on a split character.
fn source_text(bytes: &[u8], eof: bool) -> Result<&str> {
    let mut end = bytes.len();
    if !eof && bytes.last().is_some_and(|b| !b.is_ascii()) {
        let from = end.saturating_sub(3);
        if let Some(lead) = bytes[from..].iter().rposition(|b| b & 0xc0 != 0x80) {
            let at = from + lead;
            if let Err(e) = std::str::from_utf8(&bytes[at..])
                && e.error_len().is_none()
            {
                end = at;
            }
        }
    }
    // The suffix needs an error location. The complete page only needs a
    // yes/no decision and can use the library's runtime CPU selection.
    simdutf8::basic::from_utf8(&bytes[..end])
        .map_err(|_| Problem::blocked("Read-only investigation requires complete UTF-8 sources."))
}

fn boundary(s: &str, mut n: usize) -> usize {
    while !s.is_char_boundary(n) {
        n -= 1;
    }
    n
}

impl Pattern<'_> {
    fn scan(&mut self, path: &str, offset: usize, line: u64, window: &str, take: usize) {
        let skip = self.next.saturating_sub(offset);
        if skip >= take {
            return;
        }
        let mut at = 0;
        let mut row = line;
        for relative in self.finder.find_iter(&window.as_bytes()[skip..]) {
            let pos = skip + relative;
            if pos >= take {
                break;
            }
            self.matches += 1;
            self.next = offset + pos + self.query.len();
            if self.hits.len() < HITS {
                row += newlines(&window[at..pos]);
                at = pos;
                let end = boundary(window, (pos + 96).min(window.len()));
                let excerpt = window[pos..end]
                    .split(['\n', '\r'])
                    .next()
                    .unwrap_or_default();
                self.hits
                    .push(json!({"path":path,"byte":offset+pos,"line":row,"excerpt":excerpt}));
            }
        }
    }
}

impl Slice {
    fn new(start: Option<usize>, line: Option<u64>, bytes: usize) -> Self {
        Self {
            start,
            line: line.or(Some(1)),
            bytes,
            text: String::new(),
            found: false,
        }
    }

    fn page(&self, path: &str, bytes: usize, revision: &str) -> Result<Page> {
        if !self.found {
            return Err(Problem::partial(
                "Requested location is past the end of this file.",
            ));
        }
        let start = self.start.unwrap();
        let next = start + self.text.len();
        let more = next < bytes;
        let cursor = more.then(|| {
            Cursor::Page(PageCursor {
                path: path.to_owned(),
                revision: revision.to_owned(),
                offset: next,
                origin: Origin::Sealed,
            })
        });
        Ok(Page {
            value: json!({"path":path,"offset":start,"line":self.line,"next_offset":next,
                "more":more,"text":self.text}),
            text: format!("\n{path} · byte {start} to {next}\n{}", self.text),
            cursor,
        })
    }

    fn collect(&mut self, offset: usize, line: u64, s: &str) -> Result<()> {
        if self.text.len() >= self.bytes {
            return Ok(());
        }
        if self.start.is_none() {
            let wanted = self.line.unwrap();
            if wanted == line {
                self.start = Some(offset);
            } else if wanted > line
                && let Some(pos) =
                    memchr_iter(b'\n', s.as_bytes()).nth((wanted - line - 1) as usize)
            {
                self.start = Some(offset + pos + 1);
            }
        }
        let Some(start) = self.start else {
            return Ok(());
        };
        let from = start.saturating_sub(offset);
        if from > s.len() {
            return Ok(());
        }
        let body = s
            .get(from..)
            .ok_or_else(|| Problem::blocked("Choose an offset at a UTF-8 character boundary."))?;
        if !self.found {
            self.line = Some(line + newlines(&s[..from]));
            self.found = true;
        }
        let n = boundary(body, (self.bytes - self.text.len()).min(body.len()));
        self.text.push_str(&body[..n]);
        if n < body.len() {
            self.bytes = self.text.len();
        }
        Ok(())
    }
}

struct Scan<'a> {
    clock: &'a Clock,
    project: Option<&'a crate::store::trust::Access>,
    patterns: Vec<Pattern<'a>>,
    // A navigation request may display screened live matches, but cannot
    // return a revision, cursor, selection or previous observation.
    navigation: bool,
    // Only an explicit search can select this path. Count completed
    // files independently on the first walk and on the fresh recheck.
    #[cfg(all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ))]
    parallel: Option<[usize; 2]>,
    #[cfg(all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ))]
    ordered: Option<Box<readers::Ordered>>,
    globs: Globs,
    output: Option<Window>,
    paths: Option<paths::Paths>,
    buffer: Box<[u8]>,
    listing: Listing,
    input: Input<'a>,
    activity: activity::Activity,
    verify: bool,
    tree: Sha256,
    // Requested only on a fresh, independent recheck of an old CLI pin.
    legacy: Option<Sha256>,
    files: usize,
    entries: usize,
    omitted: usize,
    bytes: u64,
}

impl Scan<'_> {
    fn mark(&mut self, kind: u8, path: &str, meta: &Metadata) {
        self.tree.update([kind]);
        self.tree.update((path.len() as u64).to_le_bytes());
        self.tree.update(path.as_bytes());
        self.tree.update(meta.dev().to_le_bytes());
        self.tree.update(meta.ino().to_le_bytes());
        self.tree.update(mode(meta).to_le_bytes());
    }

    fn file(&mut self, dir: &Dir, name: &str, path: &str, single: bool) -> Result<()> {
        self.clock.guard()?;
        if let Input::Folder(scope) = self.input {
            return self.folder_file(scope, dir, name, path);
        }
        if self.paths.is_some() {
            let meta = dir
                .symlink_metadata(name)
                .map_err(|e| Problem::io("Cannot identify a source name", e))?;
            if !regular_leaf(&meta, usize::MAX) {
                return Err(Problem::blocked(
                    "Files must be single-link ordinary files with supported modes.",
                ));
            }
            self.mark(b'p', path, &meta);
            if !self.verify
                && let Some(page) = self.paths.as_mut()
            {
                page.visit(self.files, path);
            }
            self.files += 1;
            return Ok(());
        }
        if let Some((scope, original)) = self.input.sealed_file(path) {
            let entry = scope.entries.get(path).ok_or_else(stale_source)?;
            let text = original.get(path).ok_or_else(stale_source)?;
            let meta = dir.symlink_metadata(name).map_err(|_| stale_source())?;
            if !entry.manifest.present
                || !regular_leaf(&meta, FILE_CAP)
                || file_identity(meta.dev(), meta.ino()) != entry.id
                || mode(&meta) != entry.manifest.mode
                || text.len() as u64 != meta.len()
            {
                return Err(stale_source());
            }
            self.mark(b'f', path, &meta);
            self.tree.update(meta.len().to_le_bytes());
            self.tree.update(text.as_bytes());
            self.files += 1;
            self.bytes += meta.len();
            return Ok(());
        }
        let (mut file, meta) = checked_leaf(dir, name, MAX_FILE)?;
        if self.buffer.is_empty() {
            self.buffer = vec![0; PAGE].into_boxed_slice();
        }
        self.mark(b'f', path, &meta);
        self.bytes += meta.len();
        if self.bytes > MAX_TOTAL {
            return Err(Problem::exhausted("Read-only selection exceeds 4 GiB."));
        }
        self.files += 1;
        self.tree.update(meta.len().to_le_bytes());
        // The prefix binds the full root, path, file identity, mode and
        // length. Hash only the contiguous body separately. Preserve the
        // original stream too if an explicit v1 revision needs comparison.
        let mut body = if single && meta.len() >= LARGE_FILE {
            if let Some(previous) = &mut self.legacy {
                previous.clone_from(&self.tree);
            }
            Some(Box::new(blake3::Hasher::new()))
        } else {
            None
        };
        checked_read(dir, name, MAX_FILE, &mut file, &meta, |file, len| {
            let mut offset = 0;
            let mut retained = 0;
            let mut line = 1;
            let mut screen = Screen::default();
            for pattern in &mut self.patterns {
                pattern.next = 0;
            }
            if len == 0
                && !self.verify
                && let Some(window) = &mut self.output
            {
                window.collect(0, 1, 1, "", true)?;
            }
            while offset < len {
                self.clock.guard()?;
                let filled = PAGE.min(len - offset);
                let buf = &mut self.buffer[..filled];
                file.read_exact(&mut buf[retained..])
                    .map_err(|e| Problem::io("Cannot read source page", e))?;
                let fresh = &buf[retained..];
                if let Some(hash) = &mut body {
                    hash.update(fresh);
                    if let Some(previous) = &mut self.legacy {
                        previous.update(fresh);
                    }
                } else {
                    self.tree.update(fresh);
                }
                if self.verify {
                    offset += filled;
                    continue;
                }
                let last = offset + filled == len;
                let text = source_text(buf, last)?;
                let take = if last {
                    filled
                } else {
                    boundary(text, text.len() - LOOKAHEAD)
                };
                screen.page(text, take)?;
                for pattern in &mut self.patterns {
                    pattern.scan(path, offset, line, text, take);
                }
                // Once all requested line locations are known, only
                // screening, hashing and any remaining match counts matter.
                let locate = if last {
                    matches!(&self.output, Some(Window::Exact(r)) if r.pending())
                } else {
                    self.output.as_ref().is_some_and(Window::needs_lines)
                        || self.patterns.iter().any(|p| p.hits.len() < HITS)
                };
                let through = if locate {
                    line + newlines(&text[..take])
                } else {
                    line
                };
                if let Some(window) = &mut self.output {
                    window.collect(offset, line, through, &text[..take], last)?;
                }
                line = through;
                offset += take;
                retained = filled - take;
                if retained > 0 {
                    buf.copy_within(take.., 0);
                }
            }
            Ok(())
        })?;
        if let Some(hash) = body {
            let prefix = self.tree.finalize_reset();
            self.tree.update(LARGE_SCHEME.as_bytes());
            self.tree.update(prefix);
            self.tree.update(hash.finalize().as_bytes());
        }
        Ok(())
    }

    /// Only the sorted sibling names of active ancestors are resident.
    /// No all-project file list is required. Directory depth is path-bounded.
    fn directory(&mut self, dir: &Dir, prefix: &str, mut remaining: usize) -> Result<()> {
        self.clock.guard()?;
        let meta = dir
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot identify directory", e))?;
        if let Input::Folder(scope) = self.input {
            scope.folder.directory(prefix, &meta)?;
        }
        self.activity.directory(dir, &meta);
        self.mark(b'd', prefix, &meta);
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        if self.verify && prefix == "." && self.revisit(dir)? {
            return Ok(());
        }
        // Keep sibling labels in one allocation. The name allowance bounds
        // every offset, including labels not yet validated for opening.
        type Span = std::ops::Range<u32>;
        const _: () = assert!(NAMES_BUDGET <= u32::MAX as usize);
        const SPARE: usize = 96 - 4 * size_of::<(Span, bool)>();
        let mut names = String::new();
        let mut children = Vec::new();
        let filter = self.globs.directory(prefix);
        self.listing.read(dir, |name, kind| {
            self.entries += 1;
            if self.entries > MAX_ENTRIES {
                return Err(Problem::exhausted(
                    "Source selection exceeds 250,000 entries.",
                ));
            }
            if self.entries.is_multiple_of(128) {
                self.clock.guard()?;
            }
            if let Input::Folder(scope) = self.input
                && !scope.folder.member(prefix, name, self.entries)?
            {
                self.omitted += 1;
                return Ok(());
            }
            if kind == Kind::Omitted
                || kind == Kind::File && (!selection::code(name) || !filter.includes(name))
            {
                self.omitted += 1;
                return Ok(());
            }
            // Preserve the original admission limit. Budget four descriptors
            // per name for initial capacity and Vec growth. Share the rest
            // between short and long names for amortized string growth.
            remaining = remaining.checked_sub(96 + name.len()).ok_or_else(|| {
                Problem::exhausted(
                    "Directory listing exceeds the 1 MiB name allowance. Select a smaller subtree.",
                )
            })?;
            let start = names.len();
            if names.capacity() - start < name.len() {
                let spare = (start + name.len()).min((children.len() + 1) * SPARE);
                names.reserve_exact(name.len() + spare);
            }
            names.push_str(name);
            children.push((start as u32..names.len() as u32, kind == Kind::Directory));
            Ok(())
        })?;
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        {
            self.ordered = readers::Ordered::start(self, prefix, &children).map(Box::new);
        }
        // With no ASCII capitals, the byte order used for the revision
        // already puts every possible alias together.
        let fold = names.bytes().any(|b| b.is_ascii_uppercase());
        let range = |span: &Span| span.start as usize..span.end as usize;
        let label = |span: &Span| &names.as_bytes()[range(span)];
        if fold {
            children.sort_unstable_by(|(a, _), (b, _)| {
                label(a)
                    .iter()
                    .map(u8::to_ascii_lowercase)
                    .cmp(label(b).iter().map(u8::to_ascii_lowercase))
            });
        } else {
            children.sort_unstable_by_key(|(span, _)| label(span));
        }
        if children
            .windows(2)
            .any(|w| label(&w[0].0).eq_ignore_ascii_case(label(&w[1].0)))
        {
            return Err(Problem::blocked(
                "Case-aliased source names are unsupported.",
            ));
        }
        if fold {
            children.sort_unstable_by_key(|(span, _)| label(span));
        }
        // Only the recursion stack retains a path. Matching pages copy
        // the names they actually return before this buffer is reused.
        let mut path = String::with_capacity(prefix.len() + 256);
        if prefix != "." {
            path.push_str(prefix);
            path.push('/');
        }
        let from = path.len();
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        let consumed = if from == 0 && self.parallel.is_some() {
            let n = self.batches(dir, &names, &children)?;
            if let Some(counts) = &mut self.parallel {
                counts[usize::from(self.verify)] = n;
            }
            if let Some(mut order) = self.ordered.take()
                && n == children.len()
            {
                order.finish(names, children);
                self.ordered = Some(order);
                return Ok(());
            }
            n
        } else {
            0
        };
        #[cfg(not(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        )))]
        let consumed = 0;
        for (span, is_dir) in children.into_iter().skip(consumed) {
            let name = &names[range(&span)];
            path.truncate(from);
            path.push_str(name);
            if is_dir {
                valid_path(&format!("{path}/file.py"))?;
                self.directory(&below(dir, name)?, &path, remaining)?;
            } else {
                // Both select_dir and descent validate the entire prefix
                // with room for a final component. Check the new component
                // plus the full joined length. Screen the complete path.
                valid_path_tail(&path, from)?;
                if !self.verify {
                    safe_text(&path)?;
                }
                self.file(dir, name, &path, false)?;
            }
        }
        Ok(())
    }

    fn pass(&mut self, base: &Path, selected: &str, folder: bool) -> Result<String> {
        self.files = 0;
        self.entries = 0;
        self.bytes = 0;
        self.omitted = 0;
        if self.paths.is_some() {
            self.tree.update(b"bolt.live-paths/1");
        } else {
            self.tree.update(b"bolt.live-scan/1");
        }
        if folder && !self.globs.is_empty() {
            self.tree
                .update(hash_json("bolt.live-globs/1", &self.globs));
        }
        let (location, dir) = root(base)?;
        let root_meta = dir
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot identify source root", e))?;
        if let Some(access) = self.project {
            access.guard()?;
            if access.root() != (location.as_path(), identity(&root_meta).as_str()) {
                return Err(stale_source());
            }
        }
        self.input.check_root(&root_meta)?;
        self.mark(b'r', ".", &root_meta);
        if folder {
            self.directory(
                &selection::select_dir(&dir, selected)?,
                selected,
                NAMES_BUDGET,
            )?;
        } else {
            with_selected(&dir, selected, |parent, name| {
                self.file(parent, name, selected, true)
            })?;
        }
        let omissions = (self.omitted as u64).to_le_bytes();
        self.tree.update(omissions);
        if let Some(previous) = &mut self.legacy {
            previous.update(omissions);
        }
        self.clock.guard()?;
        Ok(hex::encode(self.tree.finalize_reset()))
    }

    // A comparison against an older tree can include unsealed inputs.
    // Reopen everything when observations overlapped a write or coverage
    // is unavailable. Use only for verification, never to accumulate hits.
    fn verify_tree(&mut self, base: &Path, path: &str) -> Result<String> {
        debug_assert!(self.verify);
        self.activity = activity::Activity::begin();
        let current = self.pass(base, path, true)?;
        if !self.activity.quiet() && self.pass(base, path, true)? != current {
            return Err(stale_source());
        }
        Ok(current)
    }

    fn check_project(&self, base: &Path) -> Result<()> {
        if let Some(access) = self.project {
            // The terminal grant may have changed during either walk. A
            // names-only page must pass this barrier as well as an excerpt.
            access.current(self.clock)?;
            let (location, dir) = root(base).map_err(|_| stale_source())?;
            if access.root() != (location.as_path(), directory_id(&dir)?.as_str()) {
                return Err(stale_source());
            }
            self.clock.guard()?;
        }
        Ok(())
    }

    fn run(
        &mut self,
        base: &Path,
        path: &str,
        folder: bool,
        comparison: Comparison<'_>,
        ui: &mut Ui,
    ) -> Result<Answer> {
        if self.navigation
            && (!folder
                || path != "."
                || !self.input.live()
                || self.paths.is_some()
                || self.output.is_some()
                || self.patterns.is_empty()
                || !matches!(comparison, Comparison::Fresh(None)))
        {
            return Err(Problem::blocked(
                "Live search requires an unpinned project root.",
            ));
        }
        let expected = comparison.revision(self, path, folder)?;
        if expected.is_some_and(|id| !crate::problem::valid_hex(id, 64)) {
            return Err(Problem::blocked(
                "Use the full 64-character lowercase scan revision.",
            ));
        }
        self.clock.admit_controller(false)?;
        self.clock
            .limits
            .permit(Some(base), &[crate::policy::Right::Read])?;
        safe_text(path)?;
        let comparing_tree = folder && !matches!(comparison, Comparison::Fresh(_));
        if comparing_tree {
            self.activity = activity::Activity::begin();
        }
        let mut first = self.pass(base, path, folder)?;
        let uninterrupted = !comparing_tree || self.activity.quiet();
        let large = !folder && self.bytes >= LARGE_FILE;
        let mismatch = || {
            Problem::stale(
                "The selected source no longer matches the requested revision. Start a fresh read or search.",
            )
        };
        if expected.is_some_and(|id| id != first) {
            // An older NymCode may have returned a v1 revision for a large
            // file. Compute v1 during the mandatory second pass, never on
            // a cursor or in place of checking the current v2 identity.
            if !large || !matches!(comparison, Comparison::Fresh(Some(_))) {
                return Err(mismatch());
            }
            self.legacy = Some(Sha256::new());
        }
        if self.files == 0 && self.paths.is_none() {
            return Err(Problem::blocked("No selected source files."));
        }
        // After an independent fresh walk, a terminal may compare with its
        // previous complete observation. The digest binds the root, filters,
        // selected objects and omissions. Content scans also screen and
        // hash every selected byte, including anything beyond the preview.
        let continued = uninterrupted
            && match comparison {
                Comparison::Fresh(_) => false,
                Comparison::Previous(_) | Comparison::Names(_) => true,
                Comparison::Recent(prior) => prior.matches(self, path, folder, &first),
            };
        let observed = if self.navigation {
            self.clock.elapsed()
        } else if continued {
            0
        } else {
            let elapsed = self.clock.elapsed();
            self.verify = true;
            if first != self.pass(base, path, folder)? {
                return Err(stale_source());
            }
            elapsed
        };
        let historical = self.legacy.take();
        let legacy = historical.is_some();
        if let Some(previous) = historical {
            let revision = hex::encode(previous.finalize());
            if expected != Some(revision.as_str()) {
                return Err(mismatch());
            }
            first = revision;
        }
        if let Some(paths) = self.paths.take() {
            self.clock.guard()?;
            self.clock
                .limits
                .permit(Some(base), &[crate::policy::Right::Read])?;
            self.check_project(base)?;
            return paths.render(self, path, first, observed, ui);
        }
        let (mut text, mut result) = if self.navigation {
            (
                format!(
                    "Live · {} files · {} bytes · {} omitted · single pass, no revision",
                    self.files, self.bytes, self.omitted
                ),
                json!({"schema":"bolt.live-search/1","scope":path,"directory":true,
                "view":"live, single pass","files":self.files,"bytes":self.bytes,"omitted":self.omitted,
                "observed_us":observed,"recheck_us":0,"host_changes":false,"model_calls":0}),
            )
        } else {
            (
                format!(
                    "Local · {} · {} files · {} bytes · {} omitted · live, rechecked",
                    short(&first),
                    self.files,
                    self.bytes,
                    self.omitted
                ),
                json!({"schema":"bolt.scan/1","scope":path,"directory":folder,"revision":first,
            "view":"live, rechecked","files":self.files,"bytes":self.bytes,"omitted":self.omitted,
            "observed_us":observed,"recheck_us":self.clock.elapsed().saturating_sub(observed),
            "host_changes":false,"model_calls":0}),
            )
        };
        if large {
            result["revision_scheme"] = json!(if legacy {
                "bolt.live-scan/1"
            } else {
                LARGE_SCHEME
            });
        }
        if continued {
            result["comparison"] = json!("prior live view");
        }
        if folder && !self.globs.is_empty() {
            text.push_str(&format!("\n  Globs  {}", self.globs.patterns().join(", ")));
            result["globs"] = json!(self.globs);
        }
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        if let Some([observed, rechecked]) = self.parallel {
            let workers = if observed + rechecked == 0 {
                0
            } else {
                readers::WORKERS
            };
            result["parallel"] =
                json!({"readers":workers,"observed_files":observed,"rechecked_files":rechecked});
            if workers == 0 {
                text.push_str("\nUsed the ordinary reader.");
            } else if self.navigation {
                text.push_str(&format!(
                    "\n{workers} concurrent readers · {observed} files searched"
                ));
            } else {
                text.push_str(&format!("\n{workers} concurrent readers · {observed} files searched · {rechecked} rechecked in parallel"));
            }
        }
        let mut cursor = None;
        if let Some(window) = &self.output {
            let page = window.page(path, self.bytes as usize, &first)?;
            let field = if matches!(window, Window::Exact(_)) {
                "ranges"
            } else {
                "page"
            };
            result[field] = page.value;
            text.push_str(&page.text);
            cursor = page.cursor;
            if let Some(Cursor::Page(page)) = &mut cursor {
                page.origin = Origin::Live {
                    policy: self.clock.limits.policy_id.clone(),
                };
            }
        } else {
            let mut results = vec![];
            for p in &self.patterns {
                text.push_str(&format!("\n{} · {} matches", p.query, p.matches));
                for hit in &p.hits {
                    text.push_str(&format!(
                        "\n  {}:{}  {}",
                        hit["path"].as_str().unwrap(),
                        hit["line"],
                        hit["excerpt"].as_str().unwrap()
                    ));
                }
                let truncated = p.matches > p.hits.len() as u64;
                if truncated {
                    text.push_str("\n  Showing the first 8 matches.");
                }
                if ui.json {
                    results.push(json!({"query":p.query,"matches":p.matches,"hits":p.hits,"truncated":truncated}));
                }
            }
            if ui.json {
                result["results"] = Value::Array(results);
            }
        }
        self.clock.guard()?;
        self.clock
            .limits
            .permit(Some(base), &[crate::policy::Right::Read])?;
        self.check_project(base)?;
        Ok(Answer {
            status: ui.answer(&text, result)?,
            cursor,
            scan: (!self.navigation).then(|| Observation {
                tree: None,
                lines: None,
                pin: Pin {
                    path: path.to_owned(),
                    directory: folder,
                    revision: first,
                },
                policy: self.clock.limits.policy_id.clone(),
            }),
        })
    }
}

fn scanner<'a>(
    clock: &'a Clock,
    queries: &'a [String],
    output: Option<Window>,
) -> Result<Scan<'a>> {
    clock.admit_controller(false)?;
    let mut seen = std::collections::BTreeSet::new();
    let mut patterns = vec![];
    for q in queries {
        validate_literal(q)?;
        safe_text(q)?;
        if !seen.insert(q) {
            return Err(Problem::blocked("Choose distinct search literals."));
        }
        patterns.push(Pattern {
            query: q,
            finder: Finder::new(q.as_bytes()),
            matches: 0,
            next: 0,
            hits: vec![],
        });
    }
    Ok(Scan {
        clock,
        project: None,
        patterns,
        navigation: false,
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        parallel: None,
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        ordered: None,
        globs: Globs::default(),
        buffer: Box::default(),
        listing: Listing::default(),
        output,
        paths: None,
        input: Input::Live,
        activity: activity::Activity::default(),
        verify: false,
        tree: Sha256::new(),
        legacy: None,
        files: 0,
        entries: 0,
        omitted: 0,
        bytes: 0,
    })
}

impl Scan<'_> {
    fn select_search(&mut self, parallel: bool, live: bool) -> Result<()> {
        self.navigation = live;
        if parallel
            || (live
                && cfg!(all(
                    target_os = "linux",
                    target_arch = "x86_64",
                    target_pointer_width = "64"
                )))
        {
            self.enable_readers()?;
        }
        Ok(())
    }

    fn enable_readers(&mut self) -> Result<()> {
        #[cfg(not(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        )))]
        return Err(Problem::blocked(
            "--parallel requires Linux x86-64. Omit it to use the ordinary reader.",
        ));
        #[cfg(all(
            target_os = "linux",
            target_arch = "x86_64",
            target_pointer_width = "64"
        ))]
        {
            self.parallel = Some([0; 2]);
            Ok(())
        }
    }
}

impl Search {
    pub fn execute(self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        if self.live && self.context.as_deref() != Some(".") {
            return Err(Problem::blocked(
                "--live requires --context . to navigate the project root.",
            ));
        }
        if self.parallel && self.context.as_deref() != Some(".") {
            return Err(Problem::blocked(
                "--parallel requires --context . to search the selected root.",
            ));
        }
        let directory = self.context.is_some();
        let path = self
            .context
            .or(self.read)
            .ok_or_else(|| Problem::blocked("Specify --context or --read."))?;
        let mut scan = scanner(clock, &self.queries, None)?;
        scan.select_search(self.parallel, self.live)?;
        scan.globs = Globs::new(&self.globs)?;
        scan.run(
            &self.base,
            &path,
            directory,
            Comparison::Fresh(self.expected_revision.as_deref()),
            ui,
        )
        .map(|answer| answer.status)
    }
}
impl ReadPage {
    pub fn execute(self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        let output = match self.lines {
            Some(ranges) => Window::Exact(Lines::parse(&ranges, self.bytes as usize)?),
            None => Window::Page(Slice::new(
                self.offset.map(|x| x as usize),
                self.line,
                self.bytes as usize,
            )),
        };
        scanner(clock, &[], Some(output))?
            .run(
                &self.base,
                &self.path,
                false,
                Comparison::Fresh(self.expected_revision.as_deref()),
                ui,
            )
            .map(|answer| answer.status)
    }
}

impl Lookup {
    fn page_request(&self) -> Result<(&str, Option<&str>, Window)> {
        Ok(match self {
            Self::Find { .. } => unreachable!(),
            Self::View(path) => match path.split_once(':') {
                Some((name, ranges)) => {
                    (name, None, Window::Exact(Lines::parse(ranges, CHAT_PAGE)?))
                }
                None => (
                    path.as_str(),
                    None,
                    Window::Page(Slice::new(None, None, CHAT_PAGE)),
                ),
            },
            Self::More(Cursor::Page(page)) => (
                page.path.as_str(),
                Some(page.revision.as_str()),
                Window::Page(Slice::new(Some(page.offset), None, CHAT_PAGE)),
            ),
            Self::Files | Self::More(Cursor::Paths(_)) => {
                return Err(Problem::blocked(
                    "A path list cannot authorize a source read.",
                ));
            }
        })
    }

    /// Multi-file selections and retained patches are reconstructed and
    /// guarded by the caller. Include object identities and membership,
    /// which need not be part of a content-only private revision.
    pub fn sealed_page(&self, scope: &Scope, files: &Files, revision: &str) -> Result<Page> {
        if matches!(self, Self::More(Cursor::Page(page)) if !matches!(page.origin, Origin::Sealed))
        {
            return Err(Problem::stale(
                "The live selection changed. Start a fresh /view.",
            ));
        }
        let (path, expected, mut window) = self.page_request()?;
        let file = files
            .get(path)
            .ok_or_else(|| Problem::blocked("Specify one approved path."))?;
        let key = crate::problem::hash_json("bolt.chat.page/1", &(scope, revision));
        if expected.is_some_and(|id| id != key) {
            return Err(Problem::stale(
                "The selected sources or private revision changed. Start a fresh /view.",
            ));
        }
        let through = if matches!(window, Window::Exact(_)) {
            1 + newlines(file)
        } else {
            1
        };
        window.collect(0, 1, through, file, true)?;
        window.page(path, file.len(), &key)
    }

    /// The terminal can reuse an existing *single* grant. A directory only
    /// authorizes code names the regular directory walk would have selected.
    pub fn live(
        &self,
        base: &Path,
        grant: &Approval,
        ui: &mut Ui,
        clock: &Clock,
        recent: Option<&Observation>,
        project: Option<&crate::store::trust::Access>,
    ) -> Option<Result<Answer>> {
        let grants = grant.summary();
        let [(kind, path)] = grants.as_slice() else {
            return None;
        };
        let folder = *kind == "read tree";
        if !folder && *kind != "read" {
            return None;
        }
        let filters = match Globs::new(&grant.globs) {
            Err(problem) => return Some(Err(problem)),
            Ok(filters) if !folder && !filters.is_empty() => return None,
            Ok(filters) => filters,
        };
        if let Self::Find {
            queries,
            parallel,
            live,
        } = self
        {
            return Some(scanner(clock, queries, None).and_then(|mut scan| {
                scan.project = project;
                if (*parallel || *live) && (!folder || *path != ".") {
                    return Err(Problem::blocked(
                        "Use --parallel or --live with a single /context . or /scope . selection.",
                    ));
                }
                scan.select_search(*parallel, *live)?;
                scan.globs = filters;
                let comparison = recent
                    .filter(|_| !*live)
                    .map_or(Comparison::Fresh(None), Comparison::Recent);
                let mut answer = scan.run(base, path, folder, comparison, ui)?;
                if folder && let Some(observed) = &mut answer.scan {
                    observed.lines = matches::lines(&scan.patterns);
                }
                Ok(answer)
            }));
        }
        let (arg, expected, output) = match self.page_request() {
            Ok(page) => page,
            Err(issue) => return Some(Err(issue)),
        };
        if folder {
            if !selection::member(path, arg) {
                return None;
            }
            if !filters.includes(arg) {
                return Some(Err(Problem::blocked(
                    "That path is outside the filtered selection.",
                )));
            }
        } else if *path != arg {
            return None;
        }
        let comparison = match self {
            Self::More(Cursor::Page(page)) => Comparison::Previous(page),
            Self::View(_) if expected.is_none() => {
                recent.map_or(Comparison::Fresh(None), Comparison::Recent)
            }
            _ => Comparison::Fresh(expected),
        };
        Some(scanner(clock, &[], Some(output)).and_then(|mut scan| {
            scan.project = project;
            scan.run(base, arg, false, comparison, ui)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::sync::{Arc, atomic::AtomicBool};

    #[test]
    fn vector_page_boundaries_match_strict_utf8() {
        // Cover misaligned heads, a split at each vector boundary and
        // truncated suffixes at both sides of a full scanner window.
        let mut storage = vec![b'.'; PAGE + 64];
        for lead in 0..64 {
            for at in [63, 64, 127, 128, 255, 256, 1023, PAGE - 4] {
                let data = &mut storage[lead..lead + PAGE];
                let limit = (at + 129).min(PAGE);
                for sequence in [
                    [0xf0, 0x9f, 0x93, 0xa6],
                    [0xe0, 0xa0, 0x80, b'.'],
                    [0xc2, 0x80, 0xc2, 0x81],
                    [0xc0, 0xaf, b'.', b'.'],
                    [0xe0, 0x9f, 0x80, b'.'],
                    [0xed, 0xa0, 0x80, b'.'],
                    [0xf4, 0x90, 0x80, 0x80],
                    [0x80, 0x80, b'.', b'.'],
                    [0xf0, 0x9f, b'.', b'.'],
                ] {
                    data[at..at + 4].copy_from_slice(&sequence);
                    for end in [at + 1, at + 2, at + 3, limit] {
                        let input = &data[..end];
                        let reference = std::str::from_utf8(input);
                        for last in [false, true] {
                            let expected = match reference {
                                Ok(s) => Some(s.len()),
                                Err(e) if !last && e.error_len().is_none() => Some(e.valid_up_to()),
                                Err(_) => None,
                            };
                            let got = source_text(input, last).ok().map(str::len);
                            assert_eq!(
                                got, expected,
                                "start {lead}, byte {at}, end {end}, {sequence:x?}, last {last}"
                            );
                        }
                    }
                }
                data[at..at + 4].fill(b'.');
            }
        }
    }

    #[test]
    fn split_utf8_agrees_with_the_complete_page_validator() {
        let compare = |input: &[u8]| {
            for eof in [false, true] {
                let reference = match std::str::from_utf8(input) {
                    Ok(s) => Some(s),
                    Err(e) if !eof && e.error_len().is_none() => {
                        Some(std::str::from_utf8(&input[..e.valid_up_to()]).unwrap())
                    }
                    Err(_) => None,
                };
                assert_eq!(
                    source_text(input, eof).ok(),
                    reference,
                    "{input:?} eof {eof}"
                );
            }
        };
        for suffix in 0..=u16::MAX {
            compare(&suffix.to_le_bytes());
        }
        for sample in ["", "漢字", "α€📦", "Aab\n文📦身", "💡𝄞£"] {
            let mut bytes = sample.as_bytes().to_owned();
            for i in 0..=bytes.len() {
                compare(&bytes[..i]);
                if i < bytes.len() {
                    let saved = bytes[i];
                    for b in [
                        0x00, 0x7f, 0x80, 0xbf, 0xc0, 0xc1, 0xc2, 0xdf, 0xe0, 0xed, 0xef, 0xf0,
                        0xf4, 0xf5, 0xff,
                    ] {
                        bytes[i] = b;
                        for end in i + 1..=bytes.len() {
                            compare(&bytes[..end]);
                        }
                    }
                    bytes[i] = saved;
                }
            }
        }
    }

    // Encode the whole example independently of the scanner's page sizes,
    // match loop and incremental digest calls. No omitted entries here.
    fn reference_revision(root: &Path, name: &str, data: &[u8], directory: bool) -> String {
        let dir = super::root(root).unwrap().1;
        let object = dir.dir_metadata().unwrap();
        let file = dir.symlink_metadata(name).unwrap();
        let mut encoded = b"bolt.live-scan/1".to_vec();
        for (tag, path, meta) in [
            (b'r', ".", &object),
            (b'd', ".", &object),
            (b'f', name, &file),
        ] {
            if !directory && tag == b'd' {
                continue;
            }
            encoded.push(tag);
            encoded.extend_from_slice(&(path.len() as u64).to_le_bytes());
            encoded.extend_from_slice(path.as_bytes());
            encoded.extend_from_slice(&meta.dev().to_le_bytes());
            encoded.extend_from_slice(&meta.ino().to_le_bytes());
            encoded.extend_from_slice(&mode(meta).to_le_bytes());
        }
        encoded.extend_from_slice(&(data.len() as u64).to_le_bytes());
        if !directory && data.len() as u64 >= LARGE_FILE {
            let prefix = Sha256::digest(&encoded);
            encoded = b"bolt.live-file/2".to_vec();
            encoded.extend_from_slice(&prefix);
            encoded.extend_from_slice(blake3::hash(data).as_bytes());
        } else {
            encoded.extend_from_slice(data);
        }
        encoded.extend_from_slice(&0u64.to_le_bytes());
        hex::encode(Sha256::digest(encoded))
    }

    #[test]
    fn multiple_pages_keep_split_utf8_matches_and_full_revision() {
        let project = tempfile::tempdir().unwrap();
        let path = project.path().join("pages.ts");
        let mut bytes = vec![b' '; LARGE_FILE as usize + 2 * PAGE + 74];
        let mut hits = Vec::new();
        for i in 1..=bytes.len() / PAGE {
            let split = i % 3 + 1;
            let start = i * PAGE - LOOKAHEAD - split;
            bytes[start..start + 6].copy_from_slice("📦ok".as_bytes());
            let end = i * PAGE - split;
            bytes[end..end + 4].copy_from_slice("🦀".as_bytes());
            bytes[end + 5] = b'\n';
            hits.push((start, i));
        }
        fs::write(&path, &bytes).unwrap();
        let clock = Clock::new(Limits::new(20, 1024), Arc::new(AtomicBool::new(false)));
        let queries = ["📦ok".to_owned(), "🦀".to_owned()];
        let mut scan = scanner(&clock, &queries, None).unwrap();
        let first = scan.pass(project.path(), "pages.ts", false).unwrap();
        assert_eq!(
            first,
            reference_revision(project.path(), "pages.ts", &bytes, false)
        );
        for pattern in &scan.patterns {
            assert_eq!(pattern.matches as usize, hits.len());
            assert_eq!(pattern.hits.len(), HITS);
        }
        for (hit, (byte, line)) in scan.patterns[0].hits.iter().zip(hits) {
            assert_eq!(hit["byte"], byte);
            assert_eq!(hit["line"], line);
        }
        scan.verify = true;
        assert_eq!(first, scan.pass(project.path(), "pages.ts", false).unwrap());
        *bytes.last_mut().unwrap() = b'!';
        fs::write(&path, &bytes).unwrap();
        assert_ne!(first, scan.pass(project.path(), "pages.ts", false).unwrap());

        let split = 4 * (PAGE - LOOKAHEAD) - 3;
        bytes[split..split + 12].copy_from_slice(b"access_token");
        fs::write(&path, &bytes).unwrap();
        assert!(
            scanner(&clock, &queries, None)
                .unwrap()
                .pass(project.path(), "pages.ts", false)
                .is_err()
        );
    }

    #[test]
    fn directory_scan_matches_complete_bytes_at_both_page_boundaries() {
        let project = tempfile::tempdir().unwrap();
        let leaf = "A rounded name.ts";
        let path = project.path().join(leaf);
        let clock = Clock::new(Limits::new(20, 1024), Arc::new(AtomicBool::new(false)));
        let queries = ["abc".to_owned(), "bca".to_owned()];
        for len in [
            0,
            1,
            17,
            511,
            512,
            PAGE - LOOKAHEAD,
            PAGE - 1,
            PAGE,
            PAGE + 1,
        ] {
            let body = "abcabc\r\n".repeat(len / 8 + 1);
            let body = &body[..len];
            fs::write(&path, body).unwrap();
            let expected = reference_revision(project.path(), leaf, body.as_bytes(), true);
            let mut scan = scanner(&clock, &queries, None).unwrap();
            assert_eq!(scan.pass(project.path(), ".", true).unwrap(), expected);
            assert_eq!((scan.files, scan.bytes), (1, len as u64));
            for pattern in &scan.patterns {
                let all = body.match_indices(pattern.query).collect::<Vec<_>>();
                assert_eq!(pattern.matches as usize, all.len());
                assert_eq!(pattern.hits.len(), HITS.min(all.len()));
                for (hit, (byte, _)) in pattern.hits.iter().zip(all) {
                    assert_eq!(hit["path"], leaf);
                    assert_eq!(hit["byte"], byte);
                    assert_eq!(hit["line"], byte / 8 + 1);
                }
            }
            scan.verify = true;
            assert_eq!(scan.pass(project.path(), ".", true).unwrap(), expected);
        }
    }

    #[cfg(unix)]
    #[test]
    fn byte_admission_and_leaf_permissions_precede_search() {
        use std::os::unix::fs::{PermissionsExt, symlink};
        let project = tempfile::tempdir().unwrap();
        let dir = root(project.path()).unwrap().1;
        let leaf = "item.ts";
        let path = project.path().join(leaf);
        let clock = Clock::new(Limits::new(20, 1024), Arc::new(AtomicBool::new(false)));
        let queries = ["abc".to_owned()];
        fs::write(&path, "abc").unwrap();
        let check = |name: &str, remaining: u64| {
            let mut scan = scanner(&clock, &queries, None).unwrap();
            scan.bytes = MAX_TOTAL - remaining;
            assert!(scan.file(&dir, name, name, false).is_err());
            assert_eq!(scan.patterns[0].matches, 0);
        };
        check(leaf, 2);
        fs::set_permissions(&path, fs::Permissions::from_mode(0o1600)).unwrap();
        check(leaf, 3);
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
        symlink(leaf, project.path().join("other.ts")).unwrap();
        check("other.ts", 3);
        fs::hard_link(&path, project.path().join("alias.ts")).unwrap();
        check(leaf, 3);
    }

    #[test]
    fn name_screening_covers_nonmatching_files() {
        let project = tempfile::tempdir().unwrap();
        let clock = Clock::new(Limits::new(20, 1024), Arc::new(AtomicBool::new(false)));
        let queries = ["visible".to_owned()];
        for i in 0..65 {
            fs::write(project.path().join(format!("file_{i}.ts")), "visible").unwrap();
        }
        let scan = || {
            scanner(&clock, &queries, None)
                .unwrap()
                .pass(project.path(), ".", true)
        };
        assert!(scan().is_ok());
        for name in [
            "late_ghp_example.py",
            "sk-12345678901234567890.ts",
            "aCCesS_tOken.rs",
        ] {
            let path = project.path().join(name);
            fs::write(&path, "no match").unwrap();
            assert!(scan().is_err(), "{name}");
            fs::remove_file(&path).unwrap();
        }
        assert!(scan().is_ok());
    }

    #[test]
    fn member_views_keep_one_comparison_without_reviving_a_selection() {
        let make = |path: &str, directory: bool| Observation {
            tree: None,
            lines: directory.then(|| "lib/rate.py:1".into()),
            pin: Pin {
                directory,
                path: path.into(),
                revision: if directory { "tree" } else { "member" }.into(),
            },
            policy: None,
        };
        let clock = Clock::new(Limits::new(20, 1024), Arc::new(AtomicBool::new(false)));
        let scan = scanner(&clock, &[], None).unwrap();
        let mut prior = make("lib", true);
        for path in ["lib/a.py", "lib/sub/b.js", "lib/a.py"] {
            let mut current = make(path, false);
            current.after_view(Some(prior));
            assert!(current.matches(&scan, "lib", true, "tree"));
            assert!(current.matches(&scan, path, false, "member"));
            assert!(!current.matches(&scan, ".", true, "tree"));
            assert!(!current.matches(&scan, "lib", true, "new"));
            assert!(!current.matches(&scan, "lib", false, "tree"));
            assert!(current.selection().is_err());
            assert_eq!(current.pin().path, path);
            prior = current;
        }
        let mut outside = make("library/same.py", false);
        outside.after_view(Some(prior));
        assert!(outside.tree.is_none());
        let mut member = make("lib/same.py", false);
        let mut old = make("lib", true);
        old.policy = Some("expired".into());
        member.after_view(Some(old));
        assert!(member.tree.is_none());
        let mut replacement = make("app", true);
        replacement.after_view(Some(make("lib", true)));
        assert!(replacement.tree.is_none());
    }

    #[test]
    fn changed_second_walk_exposes_a_different_revision_even_without_a_hit() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("same.py");
        fs::write(&path, "alpha").unwrap();
        let queries = vec!["missing".into()];
        let clock = Clock::new(Limits::new(10, 1024), Arc::new(AtomicBool::new(false)));
        let mut scan = scanner(&clock, &queries, None).unwrap();
        let first = scan.pass(dir.path(), ".", true).unwrap();
        scan.verify = true;
        fs::write(&path, "bravo").unwrap();
        assert_ne!(first, scan.pass(dir.path(), ".", true).unwrap());
        fs::write(dir.path().join("new.ts"), "missing").unwrap();
        assert_ne!(first, scan.pass(dir.path(), ".", true).unwrap());
        assert!(scan.patterns[0].hits.is_empty());
    }

    #[test]
    fn live_lookup_reuses_only_a_complete_matching_content_observation() {
        let clock = Clock::new(Limits::new(10, 1024), Arc::new(AtomicBool::new(false)));
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("widget.ts");
        std::fs::write(&file, "let price = 1;").unwrap();
        let pass = |needle: &str| {
            let queries = [needle.to_string()];
            let mut scan = scanner(&clock, &queries, None).unwrap();
            let version = scan.pass(dir.path(), ".", true).unwrap();
            (version, scan.patterns[0].matches)
        };
        let (version, hits) = pass("price");
        assert_eq!(hits, 1);
        let mut prior = Observation {
            tree: None,
            lines: None,
            pin: Pin {
                directory: true,
                path: ".".into(),
                revision: version,
            },
            policy: None,
        };
        let terms = ["rate".to_string()];
        let scan = scanner(&clock, &terms, None).unwrap();
        let (same, hits) = pass("rate");
        assert_eq!(hits, 0);
        assert!(prior.matches(&scan, ".", true, &same));
        assert!(!prior.matches(&scan, ".", false, &same));
        assert!(!prior.matches(&scan, "nested", true, &same));
        prior.policy = Some("changed".into());
        assert!(!prior.matches(&scan, ".", true, &same));
        prior.policy = None;
        std::fs::write(dir.path().join("new.ts"), "// rate").unwrap();
        let (changed, hits) = pass("rate");
        assert_eq!(hits, 1);
        assert!(!prior.matches(&scan, ".", true, &changed));
        std::fs::remove_file(dir.path().join("new.ts")).unwrap();
        std::fs::write(&file, "let price = 2;").unwrap();
        let (changed, _) = pass("price");
        assert!(!prior.matches(&scan, ".", true, &changed));
        // A fresh lookup on changed inputs rechecks its own new revision.
        assert_eq!(
            Comparison::Recent(&prior)
                .revision(&scan, ".", true)
                .unwrap(),
            None
        );
    }

    #[test]
    fn earlier_comparison_requires_the_same_live_page_grant_and_policy() {
        let clock = Clock::new(Limits::new(10, 1024), Arc::new(AtomicBool::new(false)));
        let mut scan = scanner(
            &clock,
            &[],
            Some(Window::Page(Slice::new(Some(123), None, CHAT_PAGE))),
        )
        .unwrap();
        let mut page = PageCursor {
            path: "widget.ts".into(),
            revision: "a".repeat(64),
            offset: 123,
            origin: Origin::Sealed,
        };
        let select = |page: &PageCursor, scan: &Scan<'_>, name: &str, tree: bool| {
            Comparison::Previous(page)
                .revision(scan, name, tree)
                .is_ok()
        };
        assert!(!select(&page, &scan, "widget.ts", false));
        page.origin = Origin::Live {
            policy: Some("other".into()),
        };
        assert!(!select(&page, &scan, "widget.ts", false));
        page.origin = Origin::Live { policy: None };
        assert!(select(&page, &scan, "widget.ts", false));
        assert!(!select(&page, &scan, "widget.ts", true));
        assert!(!select(&page, &scan, "other.ts", false));
        page.offset = 124;
        assert!(!select(&page, &scan, "widget.ts", false));
        page.offset = 123;
        scan.output = None;
        assert!(!select(&page, &scan, "widget.ts", false));
    }

    #[test]
    fn word_filter_and_streaming_classifier_agree_across_boundaries() {
        for word in [
            "abc",
            "AKIA0123456789example",
            "sk-review-0123456789abcdefghij",
            "t".repeat(120_000).as_str(),
            "ghp_example",
            "1234567890abcdefghij-not-hex-abcdefghijklmnopaaa",
            "abcdefghijk0123456789",
            "xxsk-review-0123456789abcdefghij",
            "client_secret",
            "aws_bearer_token_bedrock=",
        ] {
            for offset in [0, 1, 2, 3, 4, 9, 20, 29, 32] {
                let body = format!("{}{} {}", " ".repeat(64 - offset), word, " ".repeat(64));
                let mut screen = Screen::default();
                let observed = screen
                    .page(&body[..96], 64)
                    .and_then(|_| screen.page(&body[64..], body.len() - 64));
                assert_eq!(
                    safe_text(&body).is_ok(),
                    observed.is_ok(),
                    "length {} offset {offset}",
                    word.len()
                );
            }
        }
    }
}

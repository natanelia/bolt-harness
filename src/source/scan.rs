//! Bounded local investigation. No index, model, journal or project code.
//! Each selected file is screened while being searched. A second, independent
//! walk reopens every input and compares content and membership before release.
mod pins;
mod readers;
use super::*;
use crate::{
    edit::validate_literal,
    problem::{Status, short},
    runtime::Clock,
    ui::Ui,
};
use clap::Args;
use memchr::{memchr_iter, memmem::Finder};
pub use pins::{Pin, Pins};
use readers::{Body, Readers};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const CHAT_PAGE: usize = 12 * 1024;
const PAGE: usize = 64 * 1024;
const LOOKAHEAD: usize = 256;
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
    /// Experimental parallel file reads for directory search. Includes the controller.
    #[arg(long, requires = "context", conflicts_with = "read", value_parser = clap::value_parser!(u8).range(1..=i64::from(readers::MAX_WORKERS)))]
    workers: Option<u8>,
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
    /// Maximum bytes. A page ends on a character boundary.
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
pub struct Cursor {
    path: String,
    revision: String,
    offset: usize,
}

pub enum Lookup {
    Find(String),
    View(String),
    More(Cursor),
}

pub struct Answer {
    pub status: Status,
    pub cursor: Option<Cursor>,
    pub scan: Option<Pin>,
}

pub struct Page {
    pub text: String,
    pub value: Value,
    pub cursor: Option<Cursor>,
}

struct Window {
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
    std::str::from_utf8(&bytes[..end])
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

impl Window {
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
        let cursor = more.then(|| Cursor {
            path: path.to_owned(),
            revision: revision.to_owned(),
            offset: next,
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
    patterns: Vec<Pattern<'a>>,
    readers: Option<Readers>,
    output: Option<Window>,
    buffer: Box<[u8]>,
    sealed: Option<(&'a Scope, &'a Original)>,
    verify: bool,
    tree: Sha256,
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

    fn file(&mut self, dir: &Dir, name: &str, path: &str) -> Result<()> {
        self.clock.guard()?;
        if let Some((scope, original)) = self.sealed {
            let entry = scope.entries.get(path).ok_or_else(stale_source)?;
            let text = original.get(path).ok_or_else(stale_source)?;
            let meta = dir.symlink_metadata(name).map_err(|_| stale_source())?;
            if !entry.manifest.present
                || !regular_leaf(&meta, FILE_CAP)
                || identity(&meta) != entry.id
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
        let (file, meta) = checked_leaf(dir, name, MAX_FILE)?;
        self.consume(dir, name, path, meta, Body::Stream(file))
    }

    fn consume(
        &mut self,
        dir: &Dir,
        name: &str,
        path: &str,
        meta: Metadata,
        body: Body<'_>,
    ) -> Result<()> {
        self.mark(b'f', path, &meta);
        self.bytes += meta.len();
        if self.bytes > MAX_TOTAL {
            return Err(Problem::exhausted("Read-only selection exceeds 4 GiB."));
        }
        self.files += 1;
        self.tree.update(meta.len().to_le_bytes());
        let mut file = match body {
            Body::Small(bytes) => {
                self.tree.update(bytes);
                if !self.verify {
                    let text = source_text(bytes, true)?;
                    disclosure::Screen::default().page(text, bytes.len())?;
                    for pattern in &mut self.patterns {
                        pattern.next = 0;
                        pattern.scan(path, 0, 1, text, text.len());
                    }
                }
                return Ok(());
            }
            Body::Stream(file) => file,
        };
        if self.buffer.is_empty() {
            self.buffer = vec![0; PAGE].into_boxed_slice();
        }
        checked_read(dir, name, MAX_FILE, &mut file, &meta, |file, len| {
            let mut offset = 0;
            let mut retained = 0;
            let mut line = 1;
            let mut screen = disclosure::Screen::default();
            for pattern in &mut self.patterns {
                pattern.next = 0;
            }
            if len == 0
                && !self.verify
                && let Some(window) = &mut self.output
            {
                window.collect(0, 1, "")?;
            }
            while offset < len {
                self.clock.guard()?;
                let filled = PAGE.min(len - offset);
                let buf = &mut self.buffer[..filled];
                file.read_exact(&mut buf[retained..])
                    .map_err(|e| Problem::io("Cannot read source page", e))?;
                self.tree.update(&buf[retained..]);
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
                if let Some(window) = &mut self.output {
                    window.collect(offset, line, &text[..take])?;
                }
                if !last {
                    line += newlines(&text[..take]);
                }
                offset += take;
                retained = filled - take;
                if retained > 0 {
                    buf.copy_within(take.., 0);
                }
            }
            Ok(())
        })
    }

    /// Only the sorted sibling names of active ancestors are resident.
    /// No all-project file list is required. Directory depth is path-bounded.
    fn directory(&mut self, dir: &Dir, prefix: &str, mut remaining: usize) -> Result<()> {
        self.clock.guard()?;
        let meta = dir
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot identify directory", e))?;
        self.mark(b'd', prefix, &meta);
        let mut children = Vec::new();
        for entry in dir
            .entries()
            .map_err(|e| Problem::io("Cannot list sources", e))?
        {
            self.entries += 1;
            if self.entries > MAX_ENTRIES {
                return Err(Problem::exhausted(
                    "Source selection exceeds 250,000 entries.",
                ));
            }
            if self.entries.is_multiple_of(128) {
                self.clock.guard()?;
            }
            let item = entry.map_err(|e| Problem::io("Cannot inspect source entry", e))?;
            let name = item
                .file_name()
                .into_string()
                .map_err(|_| Problem::blocked("Invalid source name."))?;
            if selection::omitted(&name) {
                self.omitted += 1;
                continue;
            }
            let kind = item
                .file_type()
                .map_err(|e| Problem::io("Cannot inspect source type", e))?;
            if kind.is_symlink() || !kind.is_dir() && !kind.is_file() {
                return Err(Problem::blocked(
                    "Directory contains links or special files. Choose one regular file.",
                ));
            }
            if !kind.is_dir() && !selection::code(&name) {
                self.omitted += 1;
                continue;
            }
            // Allow for each String descriptor, allocation and Vec growth.
            remaining = remaining.checked_sub(96 + name.capacity()).ok_or_else(|| {
                Problem::exhausted(
                    "Directory listing exceeds the 1 MiB name allowance. Select a smaller subtree.",
                )
            })?;
            children.push((name, kind.is_dir()));
        }
        children.sort_unstable_by(|(a, _), (b, _)| {
            a.bytes()
                .map(|c| c.to_ascii_lowercase())
                .cmp(b.bytes().map(|c| c.to_ascii_lowercase()))
        });
        if children
            .windows(2)
            .any(|w| w[0].0.eq_ignore_ascii_case(&w[1].0))
        {
            return Err(Problem::blocked(
                "Case-aliased source names are unsupported.",
            ));
        }
        children.sort_unstable();
        let batch = self.readers.as_ref().map_or(0, Readers::batch);
        let mut pending = Vec::new();
        for (name, is_dir) in children {
            let path = if prefix == "." {
                name.clone()
            } else {
                format!("{prefix}/{name}")
            };
            if is_dir {
                if !pending.is_empty() {
                    self.read_siblings(dir, std::mem::take(&mut pending))?;
                }
                valid_path(&format!("{path}/file.py"))?;
                self.directory(&below(dir, &name)?, &path, remaining)?;
            } else {
                valid_path(&path)?;
                if !self.verify {
                    safe_text(&path)?;
                }
                if batch == 0 {
                    self.file(dir, &name, &path)?;
                } else {
                    pending.push(path);
                    if pending.len() == batch {
                        self.read_siblings(dir, std::mem::take(&mut pending))?;
                    }
                }
            }
        }
        if !pending.is_empty() {
            self.read_siblings(dir, pending)?;
        }
        Ok(())
    }

    fn pass(&mut self, base: &Path, selected: &str, folder: bool) -> Result<String> {
        self.files = 0;
        self.entries = 0;
        self.bytes = 0;
        self.omitted = 0;
        self.tree.update(b"bolt.live-scan/1");
        let (_, dir) = root(base)?;
        let root_meta = dir
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot identify source root", e))?;
        if self
            .sealed
            .is_some_and(|(scope, _)| scope.root_id != identity(&root_meta))
        {
            return Err(stale_source());
        }
        self.mark(b'r', ".", &root_meta);
        if folder {
            self.directory(
                &selection::select_dir(&dir, selected)?,
                selected,
                NAMES_BUDGET,
            )?;
        } else {
            with_selected(&dir, selected, |parent, name| {
                self.file(parent, name, selected)
            })?;
        }
        self.tree.update((self.omitted as u64).to_le_bytes());
        self.clock.guard()?;
        Ok(hex::encode(self.tree.finalize_reset()))
    }

    fn run(
        &mut self,
        base: &Path,
        path: &str,
        folder: bool,
        expected: Option<&str>,
        ui: &mut Ui,
    ) -> Result<Answer> {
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
        let first = self.pass(base, path, folder)?;
        if expected.is_some_and(|id| id != first) {
            return Err(Problem::stale(
                "The selected source no longer matches the requested revision. Start a fresh read or search.",
            ));
        }
        if self.files == 0 {
            return Err(Problem::blocked("No selected source files."));
        }
        let observed = self.clock.elapsed();
        self.verify = true;
        let second = self.pass(base, path, folder)?;
        if first != second {
            return Err(stale_source());
        }
        let mut text = format!(
            "Local · {} · {} files · {} bytes · {} omitted · live, rechecked",
            short(&first),
            self.files,
            self.bytes,
            self.omitted
        );
        let mut result = json!({"schema":"bolt.scan/1","scope":path,"directory":folder,"revision":first,
            "view":"live, rechecked","files":self.files,"bytes":self.bytes,"omitted":self.omitted,
            "observed_us":observed,"recheck_us":self.clock.elapsed().saturating_sub(observed),
            "host_changes":false,"model_calls":0});
        if let Some(readers) = &self.readers {
            result["queued_file_reads"] = json!(readers.queued);
        }
        let mut cursor = None;
        if let Some(window) = &self.output {
            let page = window.page(path, self.bytes as usize, &first)?;
            result["page"] = page.value;
            text.push_str(&page.text);
            cursor = page.cursor;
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
                results.push(json!({"query":p.query,"matches":p.matches,"hits":p.hits,"truncated":truncated}));
            }
            result["results"] = json!(results);
        }
        self.clock.guard()?;
        self.clock
            .limits
            .permit(Some(base), &[crate::policy::Right::Read])?;
        Ok(Answer {
            status: ui.answer(&text, result)?,
            cursor,
            scan: Some(Pin {
                path: path.to_owned(),
                directory: folder,
                revision: first,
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
        patterns,
        readers: None,
        buffer: Box::default(),
        output,
        sealed: None,
        verify: false,
        tree: Sha256::new(),
        files: 0,
        entries: 0,
        omitted: 0,
        bytes: 0,
    })
}

impl Search {
    pub fn execute(self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        let directory = self.context.is_some();
        let path = self
            .context
            .or(self.read)
            .ok_or_else(|| Problem::blocked("Specify --context or --read."))?;
        let mut scan = scanner(clock, &self.queries, None)?;
        scan.readers = self.workers.filter(|count| *count > 1).map(Readers::new);
        scan.run(
            &self.base,
            &path,
            directory,
            self.expected_revision.as_deref(),
            ui,
        )
        .map(|answer| answer.status)
    }
}
impl ReadPage {
    pub fn execute(self, ui: &mut Ui, clock: &Clock) -> Result<Status> {
        let output = Window::new(
            self.offset.map(|x| x as usize),
            self.line,
            self.bytes as usize,
        );
        scanner(clock, &[], Some(output))?
            .run(
                &self.base,
                &self.path,
                false,
                self.expected_revision.as_deref(),
                ui,
            )
            .map(|answer| answer.status)
    }
}

impl Lookup {
    fn page_request(&self) -> (&str, Option<&str>, Window) {
        match self {
            Self::Find(_) => unreachable!(),
            Self::View(path) => (path, None, Window::new(None, None, CHAT_PAGE)),
            Self::More(c) => (
                &c.path,
                Some(&c.revision),
                Window::new(Some(c.offset), None, CHAT_PAGE),
            ),
        }
    }

    /// Multi-file selections and retained patches are reconstructed and
    /// guarded by the caller. Include object identities and membership,
    /// which need not be part of a content-only private revision.
    pub fn sealed_page(&self, scope: &Scope, files: &Files, revision: &str) -> Result<Page> {
        let (path, expected, mut window) = self.page_request();
        let file = files
            .get(path)
            .ok_or_else(|| Problem::blocked("Specify one approved path."))?;
        let key = crate::problem::hash_json("bolt.chat.page/1", &(scope, revision));
        if expected.is_some_and(|id| id != key) {
            return Err(Problem::stale(
                "The selected sources or private revision changed. Start a fresh /view.",
            ));
        }
        window.collect(0, 1, file)?;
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
    ) -> Option<Result<Answer>> {
        let grants = grant.summary();
        let [(kind, path)] = grants.as_slice() else {
            return None;
        };
        let folder = *kind == "read tree";
        if !folder && *kind != "read" {
            return None;
        }
        if let Self::Find(query) = self {
            return Some(
                scanner(clock, std::slice::from_ref(query), None)
                    .and_then(|mut scan| scan.run(base, path, folder, None, ui)),
            );
        }
        let (arg, expected, output) = self.page_request();
        if folder {
            let relative = if *path == "." {
                arg
            } else {
                arg.strip_prefix(path)?.strip_prefix('/')?
            };
            if relative.split('/').any(selection::omitted) || !selection::code(relative) {
                return None;
            }
        } else if *path != arg {
            return None;
        }
        Some(
            scanner(clock, &[], Some(output))
                .and_then(|mut scan| scan.run(base, arg, false, expected, ui)),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::sync::{Arc, atomic::AtomicBool};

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
                let mut screen = disclosure::Screen::default();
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

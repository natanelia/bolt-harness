//! Bounded, non-executing workspace reads. Directory handles confine each
//! operation. There is no repository discovery or evaluation on this path.
use crate::checker::Language;
use crate::edits::{MAX_PATCH, MAX_SOURCE, check_base};
use crate::problem::{Problem, Result, digest};
use cap_fs_ext::{DirExt, FollowSymlinks, MetadataExt, OpenOptionsFollowExt};
use cap_std::{
    ambient_authority,
    fs::{Dir, Metadata, OpenOptions},
};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::Read,
    path::{Component, Path, PathBuf},
};

pub const MAX_READ: usize = 512 * 1024;
pub const MAX_HITS: usize = 40;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Manifest {
    pub path: String,
    pub bytes: usize,
    pub mode: u32,
    pub content: String,
    pub revision: String,
}

impl Manifest {
    pub fn new(path: &str, mode: u32, source: &str) -> Self {
        let content = digest("bolt.file/1", &[source.as_bytes()]);
        let revision = digest(
            "bolt.working/1",
            &[
                path.as_bytes(),
                b"file",
                &mode.to_be_bytes(),
                content.as_bytes(),
            ],
        );
        Self {
            path: path.into(),
            bytes: source.len(),
            mode,
            content,
            revision,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Snapshot {
    pub language: Language,
    pub manifest: Manifest,
    pub source: String,
    pub root: Option<PathBuf>,
    pub root_id: Option<String>,
    pub file_id: Option<String>,
}

#[derive(Debug, PartialEq, Eq)]
pub struct FileView {
    pub source: String,
    pub manifest: Manifest,
    id: String,
}

fn identity(m: &Metadata) -> String {
    digest(
        "bolt.object/1",
        &[&m.dev().to_le_bytes(), &m.ino().to_le_bytes()],
    )
}

fn mode(m: &Metadata) -> u32 {
    #[cfg(unix)]
    {
        cap_std::fs::MetadataExt::mode(m) & 0o7777
    }
    #[cfg(windows)]
    {
        if m.permissions().readonly() {
            0o444
        } else {
            0o644
        }
    }
}

fn ordinary(m: &Metadata) -> bool {
    #[cfg(windows)]
    if cap_std::fs::MetadataExt::file_attributes(m) & 0x400 != 0 {
        return false;
    }
    m.is_file() && !m.is_symlink()
}

/// An operator selects a root. Parent aliases (e.g. /var on macOS) are
/// resolved outside it. Never follow links at or below the selected root.
pub fn root(path: &Path) -> Result<(PathBuf, Dir)> {
    let abs = std::path::absolute(path).map_err(|e| Problem::io("Invalid root", e))?;
    let name = abs
        .file_name()
        .ok_or_else(|| Problem::blocked("Select a named project directory."))?;
    let parent = abs
        .parent()
        .unwrap()
        .canonicalize()
        .map_err(|e| Problem::io("Cannot resolve root parent", e))?;
    let dir = Dir::open_ambient_dir(&parent, ambient_authority())
        .map_err(|e| Problem::io("Cannot open root parent", e))?;
    let handle = dir
        .open_dir_nofollow(name)
        .map_err(|e| Problem::io("Cannot open a non-link root", e))?;
    let canonical = parent.join(name);
    if canonical.to_str().is_none() || canonical.as_os_str().len() > 4096 {
        return Err(Problem::blocked("Use a UTF-8 root within the path limit."));
    }
    Ok((canonical, handle))
}

pub fn component_ok(part: &str) -> bool {
    if part.is_empty()
        || part.len() > 255
        || matches!(part, "." | "..")
        || part.ends_with([' ', '.'])
        || !part
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_. ".contains(&b))
    {
        return false;
    }
    let upper = part
        .split('.')
        .next()
        .unwrap()
        .trim_end()
        .to_ascii_uppercase();
    !matches!(upper.as_str(), "PRN" | "AUX" | "CON" | "NUL")
        && !(upper.len() == 4
            && (upper.starts_with("COM") || upper.starts_with("LPT"))
            && upper.as_bytes()[3].is_ascii_digit())
}

fn checked_leaf(dir: &Dir, name: &str, limit: usize) -> Result<cap_std::fs::File> {
    let meta = dir
        .symlink_metadata(name)
        .map_err(|e| Problem::io("Cannot inspect the selected file", e))?;
    if !ordinary(&meta) {
        return Err(Problem::blocked(
            "Only regular, non-link files can be read.",
        ));
    }
    if meta.len() > limit as u64 {
        return Err(Problem::exhausted(
            "The selected file exceeds its byte limit.",
        ));
    }
    let mut opts = OpenOptions::new();
    opts.read(true).follow(FollowSymlinks::No);
    #[cfg(unix)]
    cap_std::fs::OpenOptionsExt::custom_flags(&mut opts, libc::O_NONBLOCK | libc::O_NOCTTY);
    let file = dir
        .open_with(name, &opts)
        .map_err(|e| Problem::io("Cannot open the selected file safely", e))?;
    let actual = file
        .metadata()
        .map_err(|e| Problem::io("Cannot identify the selected file", e))?;
    if !ordinary(&actual)
        || actual.nlink() != 1
        || actual.len() > limit as u64
        || mode(&actual) & 0o7000 != 0
    {
        return Err(Problem::blocked(
            "Special modes, hard links, oversized files and non-regular files are excluded.",
        ));
    }
    #[cfg(unix)]
    if identity(&meta) != identity(&actual) {
        return Err(Problem::stale("The file changed during opening."));
    }
    Ok(file)
}

fn stamp(m: &Metadata) -> Result<(String, u64, u32, cap_std::time::SystemTime)> {
    Ok((
        identity(m),
        m.len(),
        mode(m),
        m.modified()
            .map_err(|e| Problem::io("Cannot read the file timestamp", e))?,
    ))
}

pub fn read_checked(dir: &Dir, name: &str, limit: usize) -> Result<Vec<u8>> {
    read_leaf(dir, name, limit).map(|(v, _, _)| v)
}
fn read_leaf(dir: &Dir, name: &str, limit: usize) -> Result<(Vec<u8>, String, u32)> {
    if !component_ok(name) {
        return Err(Problem::blocked("Unsupported file name or path alias."));
    }
    let mut file = checked_leaf(dir, name, limit)?;
    let inspect = |f: &cap_std::fs::File| -> Result<_> {
        stamp(
            &f.metadata()
                .map_err(|e| Problem::io("Cannot identify the open file", e))?,
        )
    };
    let before = inspect(&file)?;
    let mut buf = Vec::with_capacity(before.1 as usize + 1);
    (&mut file)
        .take((limit + 1) as u64)
        .read_to_end(&mut buf)
        .map_err(|e| Problem::io("File read failed", e))?;
    if buf.len() != before.1 as usize
        || before != inspect(&file)?
        || before != inspect(&checked_leaf(dir, name, limit)?)?
    {
        return Err(Problem::stale("The selected file changed while reading."));
    }
    Ok((buf, before.0, before.2))
}

pub fn file_view(dir: &Dir, name: &str, limit: usize) -> Result<FileView> {
    let (buf, id, mode) = read_leaf(dir, name, limit)?;
    let source =
        String::from_utf8(buf).map_err(|_| Problem::blocked("This path requires UTF-8 text."))?;
    if source.contains('\0') {
        return Err(Problem::blocked("Binary data is excluded."));
    }
    Ok(FileView {
        manifest: Manifest::new(name, mode, &source),
        source,
        id,
    })
}

pub fn patch_view(path: &Path) -> Result<FileView> {
    let path = std::path::absolute(path).map_err(|e| Problem::io("Invalid patch path", e))?;
    let name = path
        .file_name()
        .and_then(|n| n.to_str())
        .filter(|n| !n.starts_with('.'))
        .ok_or_else(|| Problem::blocked("Select a named, non-hidden patch file."))?;
    let parent = path
        .parent()
        .ok_or_else(|| Problem::blocked("Select a patch path."))?;
    let (_, dir) = root(parent)?;
    file_view(&dir, name, MAX_PATCH)
}

impl Snapshot {
    pub fn bundled(language: Language) -> Self {
        let source = language.source().to_string();
        Self {
            language,
            manifest: Manifest::new(language.file(), 0o644, &source),
            source,
            root: None,
            root_id: None,
            file_id: None,
        }
    }
    pub fn capture(path: &Path, selected: Option<Language>) -> Result<Self> {
        let (root, dir) = root(path)?;
        let root_id = identity(
            &dir.dir_metadata()
                .map_err(|e| Problem::io("Cannot identify the root", e))?,
        );
        let mut found = None;
        for l in Language::ALL {
            if selected.is_some_and(|x| x != l) {
                continue;
            }
            match dir.symlink_metadata(l.file()) {
                Ok(_) => {
                    if found.is_some() {
                        return Err(Problem::blocked(
                            "Select --language for a base containing multiple graph files.",
                        ));
                    }
                    found = Some(l);
                }
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
                Err(e) => return Err(Problem::io("Cannot identify the approved path", e)),
            }
        }
        let language = found.ok_or_else(|| {
            Problem::partial("Required fixture unavailable. Supply graph.py, graph.js or graph.ts.")
        })?;
        let file = file_view(&dir, language.file(), MAX_SOURCE)?;
        check_base(language, &file.source)?;
        Ok(Self {
            language,
            manifest: file.manifest,
            source: file.source,
            root: Some(root),
            root_id: Some(root_id),
            file_id: Some(file.id),
        })
    }
    pub fn revalidate(&self) -> Result<()> {
        let now = match &self.root {
            Some(path) => Self::capture(path, Some(self.language)).map_err(|_| {
                Problem::stale(
                    "The working preimage is unavailable, changed or no longer permitted.",
                )
            })?,
            None => Self::bundled(self.language),
        };
        if &now != self {
            return Err(Problem::stale(
                "The working preimage, file identity or mode changed.",
            ));
        }
        Ok(())
    }
    pub fn candidate(&self, source: &str) -> Manifest {
        Manifest::new(self.language.file(), self.manifest.mode, source)
    }
}

pub fn is_sensitive(text: &str) -> bool {
    let lower = text.to_ascii_lowercase();
    [
        "private key",
        "password",
        "passwd",
        "api_key",
        "api-key",
        "apikey",
        "secret",
        "bearer ",
        "authorization",
        "access_token",
        "auth_token",
        "session_token",
        "ghp_",
        "github_pat_",
        "sk-",
        "akia",
        "client_secret",
        "://",
    ]
    .iter()
    .any(|needle| lower.contains(needle))
        || text
            .split(|c: char| !c.is_ascii_alphanumeric() && c != '_' && c != '-')
            .any(|s| s.len() >= 40)
}

fn inspect_file(base: &Path, path: &Path) -> Result<FileView> {
    if path.as_os_str().len() > 1024 {
        return Err(Problem::blocked("The path is too long."));
    }
    let (_, mut dir) = root(base)?;
    let mut parts = path.components().peekable();
    while let Some(component) = parts.next() {
        let part = match component {
            Component::Normal(p) => p.to_str().unwrap_or(""),
            _ => "",
        };
        if !component_ok(part) || part.starts_with('.') || is_sensitive(part) {
            return Err(Problem::blocked(
                "Select a relative, non-sensitive source path without hidden or special components.",
            ));
        }
        if parts.peek().is_none() {
            if !matches!(
                part.rsplit('.').next(),
                Some(
                    "py" | "pyi"
                        | "tsx"
                        | "ts"
                        | "js"
                        | "jsx"
                        | "cjs"
                        | "mjs"
                        | "rs"
                        | "go"
                        | "c"
                        | "cpp"
                        | "h"
                        | "md"
                )
            ) {
                return Err(Problem::blocked(
                    "Only supported source and Markdown files are eligible.",
                ));
            }
            let mut view = file_view(&dir, part, MAX_READ)?;
            view.manifest = Manifest::new(path.to_str().unwrap(), view.manifest.mode, &view.source);
            return Ok(view);
        }
        dir = dir
            .open_dir_nofollow(part)
            .map_err(|e| Problem::io("Cannot open a non-link directory", e))?;
        if !matches!(dir.symlink_metadata(".git"),Err(e) if e.kind()==std::io::ErrorKind::NotFound)
        {
            return Err(Problem::blocked(
                "Nested repositories require their own explicit root.",
            ));
        }
    }
    Err(Problem::blocked("Specify one source file."))
}

pub fn visible(s: &str, limit: usize) -> String {
    let mut out = String::new();
    for c in s.chars() {
        if out.len() >= limit {
            out.push('…');
            break;
        }
        if (' '..='~').contains(&c) {
            out.push(c)
        } else {
            out.extend(c.escape_default())
        }
    }
    out
}

#[derive(Serialize, Debug)]
pub struct Hit {
    pub line: usize,
    pub offset: usize,
    pub end: usize,
    pub preview: String,
}
#[derive(Serialize, Debug, Default)]
pub struct Matches {
    pub query_index: usize,
    pub matches: usize,
    pub hits: Vec<Hit>,
    pub truncated: bool,
    #[serde(skip)]
    next: usize,
}
#[derive(Serialize, Debug)]
pub struct Answer {
    pub manifest: Manifest,
    pub results: Vec<Matches>,
    pub scope: &'static str,
}

fn search(source: &str, queries: &[String], limit: usize) -> Result<Vec<Matches>> {
    use aho_corasick::{AhoCorasick, AhoCorasickKind};
    let mut groups: Vec<_> = (0..queries.len())
        .map(|query_index| Matches {
            query_index,
            ..Matches::default()
        })
        .collect();
    let sensitive = is_sensitive(source);
    let candidates = AhoCorasick::builder()
        .kind(Some(AhoCorasickKind::ContiguousNFA))
        .build(queries)
        .map_err(|_| Problem::exhausted("These literals exceed the search budget."))?;
    // Overlapping hits across patterns are allowed. Each pattern has its
    // own cursor, so a search result equals an independent match_indices.
    // Preview extraction is bounded even for a single 512 KiB line.
    let mut base = 0;
    for (line_no, line) in source.split_inclusive('\n').enumerate() {
        for m in candidates.find_overlapping_iter(line) {
            let group = &mut groups[m.pattern().as_usize()];
            let offset = base + m.start();
            if offset < group.next {
                continue;
            }
            group.next = base + m.end();
            group.matches += 1;
            if group.hits.len() >= limit {
                group.truncated = true;
                continue;
            }
            let preview = if sensitive {
                "[preview withheld]".into()
            } else {
                let start = line.floor_char_boundary(m.start().saturating_sub(64));
                let stop = line.floor_char_boundary((start + 200).min(line.len()));
                let mut value = visible(line[start..stop].trim_end(), 200);
                if stop != line.len() && !value.ends_with('…') {
                    value.push('…');
                }
                value
            };
            group.hits.push(Hit {
                line: line_no + 1,
                offset,
                end: group.next,
                preview,
            });
        }
        base += line.len();
    }
    Ok(groups)
}

pub fn ask(base: &Path, path: &Path, queries: &[String], limit: usize) -> Result<Answer> {
    if queries.is_empty()
        || queries.len() > 8
        || queries.iter().map(String::len).sum::<usize>() > 1024
        || queries
            .iter()
            .any(|q| q.is_empty() || q.contains(['\n', '\r', '\0']) || is_sensitive(q))
        || !(1..=MAX_HITS).contains(&limit)
    {
        return Err(Problem::blocked(
            "Provide up to eight non-sensitive single-line literals totaling at most 1,024 bytes and an individual limit of 1 to 40.",
        ));
    }
    let view = inspect_file(base, path)?;
    let results = search(&view.source, queries, limit)?;
    let now = inspect_file(base, path)?;
    if now.manifest != view.manifest || now.id != view.id {
        return Err(Problem::stale(
            "The file changed before the answer was ready.",
        ));
    }
    Ok(Answer {
        manifest: view.manifest,
        results,
        scope: "literal matches in one rechecked working file only",
    })
}

/// Compare the existing ancestor *after* acquiring the directory handle used
/// for creation. File identities cover aliases on case-insensitive volumes.
/// The operation never needs permission to alter an existing source object.
pub fn excludes(base: Option<&Path>, ancestor: &Path, handle: &Dir) -> Result<()> {
    let Some(base) = base else { return Ok(()) };
    let forbidden =
        || Problem::blocked("The destination must be outside the selected source tree.");
    let resolve = |path: &Path| {
        fs::canonicalize(path).map_err(|e| Problem::io("Cannot resolve the selected directory", e))
    };
    let dir_id = |dir: &Dir| {
        dir.dir_metadata()
            .map(|m| identity(&m))
            .map_err(|e| Problem::io("Cannot identify the selected directory", e))
    };
    let identify = |path: &Path| {
        let dir = Dir::open_ambient_dir(path, ambient_authority())
            .map_err(|e| Problem::io("Cannot inspect a destination ancestor", e))?;
        dir_id(&dir)
    };
    let location = resolve(ancestor)?;
    let project = resolve(base)?;
    if location.starts_with(&project) {
        return Err(forbidden());
    }
    let base_id = identify(&project)?;
    let handle_id = dir_id(handle)?;
    for path in location.ancestors() {
        let id = identify(path)?;
        if id == base_id {
            return Err(forbidden());
        }
        if path == location && id != handle_id {
            return Err(Problem::stale("The destination changed during resolution."));
        }
    }
    Ok(())
}

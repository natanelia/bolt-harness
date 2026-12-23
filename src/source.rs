//! Bounded, non-executing workspace reads. Directory handles confine each
//! operation. There is no repository discovery or evaluation on this path.
mod selection;
use crate::problem::{Problem, Result, digest};
use cap_fs_ext::{DirExt, FollowSymlinks, MetadataExt, OpenOptionsFollowExt};
use cap_std::{
    ambient_authority,
    fs::{Dir, Metadata, OpenOptions},
};
pub use selection::{Approval, Inventory};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::Read,
    path::{Path, PathBuf},
};

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Manifest {
    pub present: bool,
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
            present: true,
            path: path.into(),
            bytes: source.len(),
            mode,
            content,
            revision,
        }
    }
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

pub const FILE_CAP: usize = 128 * 1024;
pub const TREE_CAP: usize = 384 * 1024;
pub const PATH_CAP: usize = 64;
pub const PATCH_CAP: usize = 160 * 1024;
use crate::problem::hash_json;
use std::collections::{BTreeMap, BTreeSet};

pub fn safe_text(s: &str) -> Result<()> {
    // Conservative guard, never a confidentiality proof. Disallow opaque data,
    // terminal controls, text direction overrides and common credential forms.
    if s.chars().any(|c| c.is_control() && !matches!(c,'\n'|'\r'|'\t')
        || matches!(c,'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}')) {
        return Err(Problem::blocked("Withheld binary content, a control character or an invisible display override."));
    }
    let l = s.to_ascii_lowercase();
    if [
        "-----begin private",
        "-----begin openssh",
        "-----begin rsa",
        "-----begin ec private",
        "authorization:",
        "bearer ",
        "ghp_",
        "github_pat_",
        "sk-proj-",
        "sk-ant-",
        "xoxb-",
        "password=",
        "password: ",
        "client_secret",
        "access_token",
        "refresh_token",
        "api_key=",
        "api_key =",
        "api-key:",
        "aws_secret_access_key",
        "session_token",
        "set-cookie:",
    ]
    .iter()
    .any(|needle| l.contains(needle))
        || l.split(|c: char| !c.is_ascii_alphanumeric() && !"_-/+".contains(c))
            .any(|s| {
                (s.starts_with("sk-") && s.len() >= 20)
                    || (s.starts_with("akia") && s.len() >= 20)
                    || (s.len() >= 44
                        && s.bytes().filter(|b| b.is_ascii_digit()).count() > 5
                        && s.bytes().filter(|b| b.is_ascii_lowercase()).count() > 7
                        && !s.bytes().all(|b| b.is_ascii_hexdigit()))
            })
    {
        return Err(Problem::blocked(
            "Withheld potential credentials. Narrow the approved input or remove sensitive data.",
        ));
    }
    Ok(())
}

pub fn valid_path(path: &str) -> Result<()> {
    if path.len() > 384
        || path.split('/').count() > 16
        || path.split('/').any(|name| {
            let s = name.to_ascii_lowercase();
            name.starts_with('.')
                || !component_ok(name)
                || [
                    "node_modules",
                    "target",
                    "vendor",
                    "__pycache__",
                    "id_rsa",
                    "id_ed25519",
                    "secrets",
                    "credentials",
                    "auth.json",
                    "npmrc",
                    "netrc",
                ]
                .contains(&s.as_str())
                || s.contains("credential")
                || s.starts_with("secrets.")
                || s.ends_with(".pem")
        })
        || !matches!(
            path.rsplit_once('.').map(|(_, ext)| ext),
            Some(
                "py" | "pyi"
                    | "js"
                    | "mjs"
                    | "cjs"
                    | "ts"
                    | "mts"
                    | "cts"
                    | "tsx"
                    | "jsx"
                    | "html"
                    | "css"
                    | "md"
                    | "txt"
                    | "rs"
                    | "go"
                    | "java"
                    | "swift"
                    | "cpp"
                    | "c"
                    | "h"
                    | "yaml"
                    | "yml"
                    | "toml"
                    | "json"
            )
        )
    {
        return Err(Problem::blocked(
            "Use a non-sensitive relative source path with '/' separators. Hidden, device and traversal names are denied.",
        ));
    }
    Ok(())
}

fn below(dir: &Dir, part: &str) -> Result<Dir> {
    let next = dir
        .open_dir_nofollow(part)
        .map_err(|e| Problem::io("Cannot open a non-link source directory", e))?;
    if !matches!(next.symlink_metadata(".git"), Err(e) if e.kind()==std::io::ErrorKind::NotFound) {
        return Err(Problem::blocked(
            "Nested repositories need their own approved root.",
        ));
    }
    Ok(next)
}

pub fn read_selected(dir: &Dir, path: &str) -> Result<FileView> {
    valid_path(path)?;
    let mut scope = dir
        .try_clone()
        .map_err(|e| Problem::io("Cannot hold source root", e))?;
    let mut parts = path.split('/').peekable();
    while let Some(part) = parts.next() {
        if parts.peek().is_none() {
            let mut file = file_view(&scope, part, FILE_CAP)?;
            safe_text(&file.source)?;
            file.manifest = Manifest::new(path, file.manifest.mode, &file.source);
            return Ok(file);
        }
        scope = below(&scope, part)?;
    }
    Err(Problem::blocked("Missing file name."))
}

pub fn external(path: &Path, limit: usize) -> Result<String> {
    let abs = std::path::absolute(path).map_err(|e| Problem::io("Invalid input file", e))?;
    let name = abs
        .file_name()
        .and_then(|p| p.to_str())
        .filter(|s| !s.starts_with('.'))
        .ok_or_else(|| Problem::blocked("Select a visible contract or patch file."))?;
    let (_, parent) = root(abs.parent().unwrap())?;
    let text = file_view(&parent, name, limit)?.source;
    safe_text(&text)?;
    Ok(text)
}

pub type Files = BTreeMap<String, String>;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Entry {
    pub manifest: Manifest,
    id: String,
    pub writable: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Scope {
    pub root: PathBuf,
    root_id: String,
    pub entries: BTreeMap<String, Entry>,
    pub inventory: Inventory,
    pub revision: String,
}

impl Scope {
    pub fn seal(base: &Path, grant: &Approval) -> Result<(Self, Files)> {
        let (root, dir) = root(base)?;
        let selected = grant.select(&dir)?;
        let root_id = identity(
            &dir.dir_metadata()
                .map_err(|e| Problem::io("Cannot identify root", e))?,
        );
        let mut entries = BTreeMap::new();
        let mut current = Files::new();
        let mut paths = BTreeSet::new();
        let mut ids = BTreeSet::new();
        let mut total = 0;
        for (path, &writable) in &selected.paths {
            if !paths.insert(path.to_ascii_lowercase()) {
                return Err(Problem::blocked(
                    "Duplicate or case-aliased path in the selected scope.",
                ));
            }
            let view = if selected.new_files.contains(path) {
                selection::absent(&dir, path)?
            } else {
                read_selected(&dir, path)?
            };
            if !ids.insert(view.id.clone()) {
                return Err(Problem::blocked("Aliased file in the selected scope."));
            }
            total += view.source.len();
            if total > TREE_CAP {
                return Err(Problem::exhausted("The selected sources exceed 384 KiB."));
            }
            entries.insert(
                path.clone(),
                Entry {
                    manifest: view.manifest,
                    id: view.id,
                    writable,
                },
            );
            current.insert(path.clone(), view.source);
        }
        let mut scope = Scope {
            root,
            root_id,
            entries,
            inventory: selected.inventory,
            revision: String::new(),
        };
        scope.revision = scope.version(&current)?;
        scope.revalidate()?;
        Ok((scope, current))
    }

    pub fn version(&self, files: &Files) -> Result<String> {
        if files.len() != self.entries.len() {
            return Err(Problem::blocked("Cannot expand a sealed scope."));
        }
        let mut nodes = vec![];
        let mut bytes = 0usize;
        for (path, entry) in &self.entries {
            let text = files
                .get(path)
                .ok_or_else(|| Problem::blocked("Missing approved source."))?;
            bytes += text.len();
            if text.len() > FILE_CAP || bytes > TREE_CAP {
                return Err(Problem::exhausted("Private revision exceeds source limit."));
            }
            safe_text(text)?;
            let meta = if !entry.manifest.present && text.is_empty() {
                entry.manifest.clone()
            } else {
                Manifest::new(path, entry.manifest.mode, text)
            };
            if !entry.writable && meta != entry.manifest {
                return Err(Problem::blocked("Read-only input cannot change."));
            }
            nodes.push((meta, entry.writable));
        }
        Ok(hash_json("bolt.project/1", &nodes))
    }
    pub fn revalidate(&self) -> Result<Files> {
        let stale = || {
            Problem::stale("Selected source, file identity or mode changed. Start a fresh task.")
        };
        let (location, dir) = root(&self.root).map_err(|_| stale())?;
        if location != self.root
            || identity(&dir.dir_metadata().map_err(|_| stale())?) != self.root_id
            || !self.inventory.current(&dir)
        {
            return Err(stale());
        }
        let mut current = Files::new();
        for (path, entry) in &self.entries {
            let view = if entry.manifest.present {
                read_selected(&dir, path)
            } else {
                selection::absent(&dir, path)
            }
            .map_err(|_| stale())?;
            if view.manifest != entry.manifest || view.id != entry.id {
                return Err(stale());
            }
            current.insert(path.clone(), view.source);
        }
        if self.version(&current)? != self.revision {
            return Err(stale());
        }
        Ok(current)
    }
    pub fn for_guest<'a>(&self, files: &'a Files) -> std::borrow::Cow<'a, Files> {
        let missing =
            |path: &String, s: &String| !self.entries[path].manifest.present && s.is_empty();
        if files.iter().any(|(path, s)| missing(path, s)) {
            std::borrow::Cow::Owned(
                files
                    .iter()
                    .filter(|(p, s)| !missing(p, s))
                    .map(|(p, s)| (p.clone(), s.clone()))
                    .collect(),
            )
        } else {
            std::borrow::Cow::Borrowed(files)
        }
    }
    pub fn paths(&self) -> Vec<serde_json::Value> {
        self.entries.iter().map(|(p,e)|serde_json::json!({"path":p,"editable":e.writable,"bytes":e.manifest.bytes,"create":!e.manifest.present})).collect()
    }
}

//! Bounded, non-executing workspace reads. Directory handles confine each
//! operation. There is no repository discovery or evaluation on this path.
mod catalog;
pub(crate) use catalog::Catalog;
pub(crate) mod across;
mod glob;
mod listing;
#[cfg(all(
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64"
))]
mod native;
pub mod scan;
mod selection;
#[cfg(test)]
use crate::problem::digest;
use crate::problem::{Problem, Result, digest_bytes};
use cap_fs_ext::{DirExt, FollowSymlinks, MetadataExt, OpenOptionsFollowExt};
use cap_std::{
    ambient_authority,
    fs::{Dir, Metadata, OpenOptions},
};
pub(crate) use nymcode_core::Screen;
pub use nymcode_core::{FILE_CAP, safe_text};
pub use selection::{Approval, Inventory};
pub(crate) use selection::{ReadSelection, protected_role};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::{Read, Seek},
    path::{Path, PathBuf},
};

// Three 256-bit identities per file otherwise keep three separate heap
// allocations for the entire live task. Keep every bit inline and preserve
// the lowercase hexadecimal representation at every serialization boundary.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct FileHash([u8; 32]);

impl FileHash {
    fn from_digest(text: &str) -> Self {
        let mut bytes = [0; 32];
        hex::decode_to_slice(text, &mut bytes).expect("internal digest is hexadecimal");
        Self(bytes)
    }

    fn encoded(self) -> [u8; 64] {
        let mut text = [0; 64];
        hex::encode_to_slice(self.0, &mut text).expect("fixed-size digest");
        text
    }
}

impl Serialize for FileHash {
    fn serialize<S: serde::Serializer>(
        &self,
        serializer: S,
    ) -> std::result::Result<S::Ok, S::Error> {
        serializer
            .serialize_str(std::str::from_utf8(&self.encoded()).expect("hexadecimal is ASCII"))
    }
}

impl<'de> Deserialize<'de> for FileHash {
    fn deserialize<D: serde::Deserializer<'de>>(
        deserializer: D,
    ) -> std::result::Result<Self, D::Error> {
        let text = String::deserialize(deserializer)?;
        if !crate::problem::valid_hex(&text, 64) {
            return Err(serde::de::Error::custom("Invalid file digest"));
        }
        Ok(Self::from_digest(&text))
    }
}

impl From<FileHash> for String {
    fn from(hash: FileHash) -> Self {
        hex::encode(hash.0)
    }
}

impl PartialEq<FileHash> for String {
    fn eq(&self, other: &FileHash) -> bool {
        self.as_bytes() == other.encoded()
    }
}

impl PartialEq<String> for FileHash {
    fn eq(&self, other: &String) -> bool {
        other == self
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Manifest {
    pub present: bool,
    pub path: String,
    pub bytes: usize,
    pub mode: u32,
    pub content: FileHash,
    pub revision: FileHash,
}

impl Manifest {
    /// Distinct from the manifest of an existing, zero-byte file.
    fn absent(path: &str) -> Self {
        let mut absent = Self::new(path, 0o644, "");
        absent.revision = FileHash(digest_bytes("bolt.absence/1", &[path.as_bytes()]));
        absent.present = false;
        absent
    }
    pub fn new(path: &str, mode: u32, source: &str) -> Self {
        let content = FileHash(digest_bytes("bolt.file/1", &[source.as_bytes()]));
        let revision = FileHash(digest_bytes(
            "bolt.working/1",
            &[
                path.as_bytes(),
                b"file",
                &mode.to_be_bytes(),
                &content.encoded(),
            ],
        ));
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
    id: FileHash,
}

pub(crate) fn directory_id(dir: &Dir) -> Result<String> {
    dir.dir_metadata()
        .map(|m| identity(&m))
        .map_err(|e| Problem::io("Cannot identify root", e))
}

fn identity(m: &Metadata) -> String {
    hex::encode(file_identity(m.dev(), m.ino()).0)
}

fn file_identity(device: u64, inode: u64) -> FileHash {
    FileHash(digest_bytes(
        "bolt.object/1",
        &[&device.to_le_bytes(), &inode.to_le_bytes()],
    ))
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

/// Use metadata from cap-std directory operations or an open file. On
/// Windows the identity and link fields require the handle-backed form.
/// Apply this rule to the final name check as well as the opened handle.
pub(crate) fn regular_leaf(meta: &Metadata, limit: usize) -> bool {
    ordinary(meta) && meta.nlink() == 1 && meta.len() <= limit as u64 && mode(meta) & 0o7000 == 0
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
    let stem = part.split('.').next().unwrap().trim_end().as_bytes();
    match stem.len() {
        3 => ![b"PRN", b"AUX", b"CON", b"NUL"]
            .iter()
            .any(|device| stem.eq_ignore_ascii_case(*device)),
        4 if stem[3].is_ascii_digit() => {
            !stem[..3].eq_ignore_ascii_case(b"COM") && !stem[..3].eq_ignore_ascii_case(b"LPT")
        }
        _ => true,
    }
}

pub(crate) fn checked_leaf(
    dir: &Dir,
    name: &str,
    limit: usize,
) -> Result<(cap_std::fs::File, Metadata)> {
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
    if !regular_leaf(&actual, limit) {
        return Err(Problem::blocked(
            "Special modes, hard links, oversized files and non-regular files are excluded.",
        ));
    }
    #[cfg(unix)]
    if stamp(&meta)? != stamp(&actual)? {
        return Err(Problem::stale("The file changed during opening."));
    }
    Ok((file, actual))
}

#[derive(PartialEq, Eq)]
struct Stamp {
    device: u64,
    inode: u64,
    length: u64,
    mode: u32,
    modified: cap_std::time::SystemTime,
    links: u64,
    #[cfg(unix)]
    changed: (i64, i64),
}
fn stamp(m: &Metadata) -> Result<Stamp> {
    Ok(Stamp {
        device: m.dev(),
        inode: m.ino(),
        length: m.len(),
        links: m.nlink(),
        mode: mode(m),
        #[cfg(unix)]
        changed: (
            cap_std::fs::MetadataExt::ctime(m),
            cap_std::fs::MetadataExt::ctime_nsec(m),
        ),
        modified: m
            .modified()
            .map_err(|e| Problem::io("Cannot read the file timestamp", e))?,
    })
}

pub fn read_checked(dir: &Dir, name: &str, limit: usize) -> Result<Vec<u8>> {
    read_leaf(dir, name, limit).map(|(v, _, _)| v)
}
/// Journal readers must not consume a delivery that is still being synced.
/// A nonblocking shared lock also keeps review responsive during a slow write.
pub fn with_journal<T>(
    dir: &Dir,
    name: &str,
    limit: usize,
    consume: impl FnOnce(&mut cap_std::fs::File, usize) -> Result<T>,
) -> Result<T> {
    if !component_ok(name) {
        return Err(Problem::blocked("Unsupported journal name."));
    }
    let (file, meta) = checked_leaf(dir, name, limit)?;
    let handle = file.into_std();
    handle
        .try_lock_shared()
        .map_err(|_| Problem::recovery("Journal busy or unavailable. No delivery."))?;
    let mut file = cap_std::fs::File::from_std(handle);
    checked_read(dir, name, limit, &mut file, &meta, consume)
}

/// Read through the writer's own locked handle, including on Windows where
/// a second handle cannot read an exclusively locked byte range. Bind the
/// handle to the directory entry and leave the cursor at the validated EOF.
pub fn with_written<T>(
    dir: &Dir,
    name: &str,
    file: &mut cap_std::fs::File,
    written: usize,
    consume: impl FnOnce(&mut cap_std::fs::File, usize) -> Result<T>,
) -> Result<T> {
    let unavailable = || Problem::recovery("Cannot validate the new journal.");
    let meta = file.metadata().map_err(|_| unavailable())?;
    if meta.len() != written as u64
        || !regular_leaf(&meta, written)
        || stamp(&meta)? != bound_leaf(dir, name, written)?
    {
        return Err(unavailable());
    }
    file.rewind().map_err(|_| unavailable())?;
    checked_read(dir, name, written, file, &meta, consume)
}

fn read_bytes(file: &mut impl Read, length: usize) -> std::io::Result<Vec<u8>> {
    let mut bytes = vec![0; length];
    file.read_exact(&mut bytes)?;
    Ok(bytes)
}

// Check the directory entry while the original descriptor still pins its
// inode. A Unix no-follow lookup supplies the same identity, mode and link
// count as opening the file again, without a second open/fstat/close. On
// Windows the handle is required for complete identity and reparse checks.
fn bound_leaf(dir: &Dir, name: &str, limit: usize) -> Result<Stamp> {
    #[cfg(unix)]
    {
        let meta = dir
            .symlink_metadata(name)
            .map_err(|e| Problem::io("Cannot confirm the selected file", e))?;
        if !regular_leaf(&meta, limit) {
            return Err(Problem::stale("The file changed during reading."));
        }
        stamp(&meta)
    }
    #[cfg(not(unix))]
    {
        stamp(&checked_leaf(dir, name, limit)?.1)
    }
}

fn stable_read<T>(
    dir: &Dir,
    name: &str,
    limit: usize,
    consume: impl FnOnce(&mut cap_std::fs::File, usize) -> std::io::Result<T>,
) -> Result<(T, FileHash, u32)> {
    if !component_ok(name) {
        return Err(Problem::blocked("Unsupported file name or path alias."));
    }
    let (mut file, meta) = checked_leaf(dir, name, limit)?;
    let read = read_handle(dir, name, limit, &mut file, &meta, consume)?;
    Ok((read, file_identity(meta.dev(), meta.ino()), mode(&meta)))
}

fn read_handle<T>(
    dir: &Dir,
    name: &str,
    limit: usize,
    file: &mut cap_std::fs::File,
    meta: &Metadata,
    consume: impl FnOnce(&mut cap_std::fs::File, usize) -> std::io::Result<T>,
) -> Result<T> {
    checked_read(dir, name, limit, file, meta, |f, len| {
        consume(f, len).map_err(|e| Problem::io("File read failed", e))
    })
}

fn checked_read<T>(
    dir: &Dir,
    name: &str,
    limit: usize,
    file: &mut cap_std::fs::File,
    meta: &Metadata,
    consume: impl FnOnce(&mut cap_std::fs::File, usize) -> Result<T>,
) -> Result<T> {
    let inspect = |f: &cap_std::fs::File| -> Result<_> {
        stamp(
            &f.metadata()
                .map_err(|e| Problem::io("Cannot identify the open file", e))?,
        )
    };
    let before = stamp(meta)?;
    let read = consume(file, before.length as usize)?;
    if file
        .read(&mut [0])
        .map_err(|e| Problem::io("Cannot confirm end of file", e))?
        != 0
        || before != inspect(file)?
        || before != bound_leaf(dir, name, limit)?
    {
        return Err(Problem::stale("The selected file changed while reading."));
    }
    Ok(read)
}

fn read_leaf(dir: &Dir, name: &str, limit: usize) -> Result<(Vec<u8>, FileHash, u32)> {
    stable_read(dir, name, limit, read_bytes)
}

fn read_text(dir: &Dir, name: &str, limit: usize) -> Result<(String, FileHash, u32)> {
    let (buf, id, mode) = read_leaf(dir, name, limit)?;
    Ok((disclose_text(buf)?, id, mode))
}

fn disclose_text(buf: Vec<u8>) -> Result<String> {
    let source =
        String::from_utf8(buf).map_err(|_| Problem::blocked("This path requires UTF-8 text."))?;
    safe_text(&source)?;
    Ok(source)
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

// Ordinary project chat budgets the immutable working set separately
// from explicit CLI scopes. Per-file, journal and provider limits remain.
impl Inventory {
    fn byte_budget(&self) -> usize {
        if self.project {
            16 * 1024 * 1024
        } else {
            TREE_CAP
        }
    }
}
pub const TREE_CAP: usize = 384 * 1024;
pub const PATH_CAP: usize = 64;
pub const PATCH_CAP: usize = 160 * 1024;
use crate::problem::hash_json;
use std::collections::{BTreeMap, BTreeSet};

pub fn valid_path(path: &str) -> Result<()> {
    valid_path_tail(path, 0)
}

// An already validated directory prefix can be shared across a listing.
// A tail shorter than the full path must be exactly one directory entry.
fn valid_path_tail(path: &str, from: usize) -> Result<()> {
    let tail = &path[from..];
    debug_assert!(from == 0 || (path[..from].ends_with('/') && !tail.contains('/')));
    if path.len() > 384
        || tail.split('/').enumerate().any(|(index, name)| {
            let lower;
            let s = if name.bytes().any(|c| c.is_ascii_uppercase()) {
                lower = name.to_ascii_lowercase();
                &*lower
            } else {
                name
            };
            index >= 16
                || name.starts_with('.')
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
                .contains(&s)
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
        ) && !selection::explicit_control(path)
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

fn with_selected<T>(dir: &Dir, path: &str, f: impl FnOnce(&Dir, &str) -> Result<T>) -> Result<T> {
    valid_path(path)?;
    let Some((parent, name)) = path.rsplit_once('/') else {
        return f(dir, path);
    };
    f(&open_parent(dir, parent)?, name)
}

fn open_parent(dir: &Dir, parent: &str) -> Result<Dir> {
    let mut parts = parent.split('/');
    let mut scope = below(dir, parts.next().unwrap())?;
    for part in parts {
        scope = below(&scope, part)?;
    }
    Ok(scope)
}

// Only the byte-for-byte comparison pass may share a directory descriptor.
// Open each path from the root again at the end of the group, including
// every nested-repository check. Never retain a handle across a decision.
fn guard_siblings(
    root: &Dir,
    parent: &str,
    compare: impl FnOnce(&Dir) -> Result<()>,
) -> Result<()> {
    if parent.is_empty() {
        return compare(root);
    }
    let dir = open_parent(root, parent)?;
    compare(&dir)?;
    let fresh = open_parent(root, parent)?;
    let id = |dir: &Dir| {
        dir.dir_metadata()
            .map(|m| (m.dev(), m.ino()))
            .map_err(|_| stale_source())
    };
    if id(&dir)? != id(&fresh)? {
        return Err(stale_source());
    }
    Ok(())
}

fn compare_bytes(file: &mut impl Read, expected: &[u8], buf: &mut [u8]) -> std::io::Result<bool> {
    for part in expected.chunks(buf.len()) {
        file.read_exact(&mut buf[..part.len()])?;
        if &buf[..part.len()] != part {
            return Ok(false);
        }
    }
    Ok(true)
}

#[cfg(all(
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64"
))]
fn guard_file(dir: &Dir, name: &str, entry: &Entry, expected: &str, buf: &mut [u8]) -> Result<()> {
    let leaf = native::Leaf::inspect(dir, name, FILE_CAP).ok_or_else(stale_source)?;
    let m = &leaf.observed;
    if leaf.len() != expected.len()
        || m.st_mode & 0o7777 != entry.manifest.mode
        || file_identity(m.st_dev, m.st_ino) != entry.id
    {
        return Err(stale_source());
    }
    leaf.consume(dir, |f| {
        if !compare_bytes(f, expected.as_bytes(), buf).map_err(|_| stale_source())? {
            return Err(stale_source());
        }
        Ok(())
    })
}

#[cfg(not(all(
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64"
)))]
use portable_guard as guard_file;
#[cfg(any(
    test,
    not(all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ))
))]
fn portable_guard(
    dir: &Dir,
    name: &str,
    entry: &Entry,
    expected: &str,
    buf: &mut [u8],
) -> Result<()> {
    let (same, id, mode) = stable_read(dir, name, FILE_CAP, |file, len| {
        if len != expected.len() {
            return Ok(false);
        }
        compare_bytes(file, expected.as_bytes(), buf)
    })?;
    if !same || entry.id != id || entry.manifest.mode != mode {
        return Err(stale_source());
    }
    Ok(())
}

fn read_selected(dir: &Dir, path: &str) -> Result<FileView> {
    #[cfg(all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ))]
    use native::selected_text;
    #[cfg(not(all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    )))]
    use read_text as selected_text;
    let (source, id, mode) = with_selected(dir, path, |parent, name| {
        selected_text(parent, name, FILE_CAP)
    })?;
    Ok(FileView {
        manifest: Manifest::new(path, mode, &source),
        source,
        id,
    })
}

fn external_directory(dir: &Path) -> Result<(PathBuf, Dir)> {
    // A user may supply "../cases.json". Resolve a final parent component
    // before asking root() for a named directory. Never follow the file.
    if matches!(
        dir.components().next_back(),
        Some(std::path::Component::ParentDir)
    ) {
        let resolved = dir
            .canonicalize()
            .map_err(|e| Problem::io("Cannot identify external input directory", e))?;
        root(&resolved)
    } else {
        root(dir)
    }
}

/// Read a private credential file into a bounded, zeroizing buffer. Keep
/// private input separate from the reader used for source or model text.
pub(crate) fn private_credentials(
    path: &Path,
    project: &Path,
    limit: usize,
) -> Result<zeroize::Zeroizing<Vec<u8>>> {
    let name = path
        .file_name()
        .and_then(|s| s.to_str())
        .ok_or_else(|| Problem::blocked("Invalid AWS file name."))?;
    let (location, dir) = external_directory(path.parent().expect("named AWS file"))?;
    excludes(Some(project), &location, &dir)?;
    let (mut file, meta) = checked_leaf(&dir, name, limit)?;
    #[cfg(unix)]
    {
        use cap_std::fs::MetadataExt as _;
        // SAFETY: geteuid reads the calling process's effective user ID.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o022 != 0 {
            return Err(Problem::blocked(
                "The AWS file has an unexpected owner or writable permissions.",
            ));
        }
    }
    read_handle(&dir, name, limit, &mut file, &meta, |file, len| {
        let mut bytes = zeroize::Zeroizing::new(vec![0; len]);
        file.read_exact(&mut bytes)?;
        Ok(bytes)
    })
}

/// Operator-supplied controls must stay outside the untrusted project.
pub fn trusted_text(path: &Path, project: &Path, limit: usize) -> Result<String> {
    let abs = std::path::absolute(path).map_err(|e| Problem::io("Invalid trusted input", e))?;
    let name = abs
        .file_name()
        .and_then(|p| p.to_str())
        .filter(|s| !s.starts_with('.'))
        .ok_or_else(|| Problem::blocked("Select a named external file."))?;
    let (location, dir) = external_directory(abs.parent().unwrap())?;
    excludes(Some(project), &location, &dir)?;
    read_text(&dir, name, limit).map(|(text, _, _)| text)
}

pub fn external(path: &Path, limit: usize) -> Result<String> {
    let abs = std::path::absolute(path).map_err(|e| Problem::io("Invalid input file", e))?;
    let name = abs
        .file_name()
        .and_then(|p| p.to_str())
        .filter(|s| !s.starts_with('.'))
        .ok_or_else(|| Problem::blocked("Select a visible contract or patch file."))?;
    let (_, parent) = external_directory(abs.parent().unwrap())?;
    read_text(&parent, name, limit).map(|(text, _, _)| text)
}

// One immutable allocation per distinct file body in a task. Forking a
// private revision or adding a guest adapter copies only names and handles.
pub type Files = BTreeMap<String, std::sync::Arc<str>>;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Entry {
    pub manifest: Manifest,
    id: FileHash,
    pub writable: bool,
    /// The selected parent/name identity. A normal edit never implies deletion.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    deletion_slot: Option<Box<str>>,
}

impl Entry {
    pub fn removable(&self) -> bool {
        self.deletion_slot.is_some()
    }
    pub fn editable(&self) -> bool {
        self.writable && !self.removable()
    }
    /// Every declared path keeps a slot. Only a creation or deletion
    /// grant can bind an empty slot to an absent manifest.
    pub fn present(&self, body: &str) -> bool {
        (self.manifest.present && !self.removable()) || !body.is_empty()
    }
    pub fn image(&self, body: &str) -> Manifest {
        if self.present(body) {
            Manifest::new(&self.manifest.path, self.manifest.mode, body)
        } else {
            Manifest::absent(&self.manifest.path)
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Scope {
    pub root: PathBuf,
    pub(crate) root_id: String,
    pub entries: BTreeMap<String, Entry>,
    pub inventory: Inventory,
    pub revision: String,
}

/// Bound to a freshly sealed working view. A deserialized receipt cannot
/// supply these bytes or opt into live-task reuse.
#[derive(Clone)]
pub struct Original {
    revision: String,
    files: Files,
}

impl std::ops::Deref for Original {
    type Target = Files;
    fn deref(&self) -> &Self::Target {
        &self.files
    }
}

fn stale_source() -> Problem {
    Problem::stale("Selected source, file identity or mode changed. Start a fresh task.")
}

// Small explicit grants keep the one-pass serializer. A whole project
// must not pin an extra JSON-sized buffer in the controller.
fn tree_hash(domain: &str, value: &impl Serialize, count: usize) -> String {
    if count > 512 {
        crate::problem::streamed_digest(domain, value).expect("typed selection is serializable")
    } else {
        hash_json(domain, value)
    }
}

struct SealedNodes<'a>(&'a BTreeMap<String, Entry>);

impl Serialize for SealedNodes<'_> {
    fn serialize<S: serde::Serializer>(
        &self,
        serializer: S,
    ) -> std::result::Result<S::Ok, S::Error> {
        serializer.collect_seq(self.0.values().map(|e| (&e.manifest, e.writable)))
    }
}

// The selected paths already form an exact, unique set. Only a spelling
// containing an uppercase letter can introduce another ASCII case alias.
fn unique_spellings(paths: &BTreeMap<String, bool>) -> Result<()> {
    let mut folded = BTreeSet::new();
    for path in paths
        .keys()
        .filter(|p| p.bytes().any(|b| b.is_ascii_uppercase()))
    {
        let lower = path.to_ascii_lowercase();
        if paths.contains_key(&lower) || !folded.insert(lower) {
            return Err(Problem::blocked(
                "Duplicate or case-aliased path in the selected scope.",
            ));
        }
    }
    Ok(())
}

impl Scope {
    /// The caller can issue different permissions on the new task. The same
    /// project, file, bytes and mode must still occupy this exact path.
    pub fn same_input(&self, prior: &Self, path: &str) -> bool {
        self.root == prior.root
            && self.root_id == prior.root_id
            && self
                .entries
                .get(path)
                .zip(prior.entries.get(path))
                .is_some_and(|(new, old)| {
                    new.manifest.present && new.id == old.id && new.manifest == old.manifest
                })
    }

    pub fn seal(base: &Path, grant: &Approval) -> Result<(Self, Original)> {
        Self::seal_at(base, grant, None)
    }

    /// Compare on the same directory handle used by select, before reading
    /// any project data. The caller still guards the entire sealed revision.
    pub(crate) fn seal_at(
        base: &Path,
        grant: &Approval,
        expected: Option<(&Path, &str)>,
    ) -> Result<(Self, Original)> {
        let (root, dir) = root(base)?;
        let root_id = directory_id(&dir)?;
        if expected.is_some_and(|(path, id)| path != root || id != root_id) {
            return Err(Problem::stale(
                "The project folder changed. Check the folder and try again.",
            ));
        }
        let selected = grant.select(&dir, expected.is_some())?;
        unique_spellings(&selected.paths)?;
        // Consuming the sorted selection transfers one copy of each path
        // and frees its old nodes as we read. Bulk collection keeps the two
        // immutable maps dense even when the input is already sorted.
        let count = selected.paths.len().min(8192);
        let mut entries = Vec::with_capacity(count);
        let mut current = Vec::with_capacity(count);
        let mut ids = std::collections::HashSet::with_capacity(count);
        let mut total = 0;
        for (path, writable) in selected.paths {
            let deletion_slot = selected
                .deletions
                .contains(&path)
                .then(|| selection::slot(&dir, &path))
                .transpose()?;
            let view = if let Some(slot) = &deletion_slot {
                let view = selection::observe_slot(&dir, &path, slot)?;
                if !writable
                    || !view.manifest.present
                    || view.source.is_empty()
                    || view.manifest.mode & 0o111 != 0
                    || view.manifest.mode & 0o200 == 0
                {
                    return Err(Problem::blocked(
                        "--delete requires an existing nonempty, owner-writable, non-executable source file.",
                    ));
                }
                view
            } else if selected.new_files.contains(&path) {
                selection::absent(&dir, &path)?
            } else {
                read_selected(&dir, &path)?
            };
            let id = view.id;
            if !ids.insert(id) {
                return Err(Problem::blocked("Aliased file in the selected scope."));
            }
            total += view.source.len();
            if total > selected.inventory.byte_budget() {
                return Err(Problem::exhausted(if selected.inventory.project {
                    "Project snapshot exceeds 16 MiB."
                } else {
                    "The selected sources exceed 384 KiB."
                }));
            }
            current.push((path.clone(), std::sync::Arc::<str>::from(view.source)));
            entries.push((
                path,
                Entry {
                    manifest: view.manifest,
                    id,
                    writable,
                    deletion_slot: deletion_slot.map(String::into_boxed_str),
                },
            ));
        }
        drop(ids);
        let current = current.into_iter().collect();
        let entries = entries.into_iter().collect();
        let mut scope = Scope {
            root,
            root_id,
            entries,
            inventory: selected.inventory,
            revision: String::new(),
        };
        // read_selected has already checked the contents and built each manifest.
        scope.revision = scope.hash_nodes(&SealedNodes(&scope.entries));
        let original = Original {
            revision: scope.revision.clone(),
            files: current,
        };
        scope.guard(&original)?;
        Ok((scope, original))
    }

    fn hash_nodes(&self, nodes: &impl Serialize) -> String {
        // Preserve established revision IDs for grants without file removal.
        // Bind the deleted preimage even when the candidate has no body.
        let removals = self
            .entries
            .values()
            .filter(|e| e.removable())
            .map(|e| &e.manifest.revision)
            .collect::<Vec<_>>();
        if removals.is_empty() {
            tree_hash("bolt.project/1", nodes, self.entries.len())
        } else {
            tree_hash("bolt.project/2", &(nodes, removals), self.entries.len())
        }
    }
    pub fn allows_deletion(&self) -> bool {
        self.entries.values().any(Entry::removable)
    }
    pub fn version(&self, files: &Files) -> Result<String> {
        self.project_id(files, None)
    }
    pub fn private_id(&self, files: &Files, original: &Original) -> Result<String> {
        if original.revision != self.revision {
            return Err(stale_source());
        }
        self.project_id(files, Some(original))
    }
    fn project_id(&self, files: &Files, original: Option<&Original>) -> Result<String> {
        if files.len() != self.entries.len() {
            return Err(Problem::blocked("Cannot expand a sealed scope."));
        }
        let mut nodes = Vec::with_capacity(self.entries.len());
        let mut bytes = 0usize;
        for (path, entry) in &self.entries {
            let text = files
                .get(path)
                .ok_or_else(|| Problem::blocked("Missing approved source."))?;
            bytes += text.len();
            if text.len() > FILE_CAP || bytes > self.inventory.byte_budget() {
                return Err(Problem::exhausted("Private revision exceeds source limit."));
            }
            let meta = if (!entry.manifest.present && text.is_empty())
                || original.and_then(|o| o.get(path)) == Some(text)
            {
                std::borrow::Cow::Borrowed(&entry.manifest)
            } else {
                safe_text(text)?;
                std::borrow::Cow::Owned(entry.image(text))
            };
            if entry.removable()
                && (meta.present && *meta != entry.manifest
                    || !entry.manifest.present
                    || entry.manifest.bytes == 0
                    || !entry.writable)
            {
                return Err(Problem::blocked(
                    "A removal grant cannot edit or create a file.",
                ));
            }
            if !entry.writable && *meta != entry.manifest {
                return Err(Problem::blocked("Read-only input cannot change."));
            }
            nodes.push((meta, entry.writable));
        }
        Ok(self.hash_nodes(&nodes))
    }
    fn current_root(&self, approved: Option<&Original>) -> Result<Dir> {
        let (location, dir) = root(&self.root).map_err(|_| stale_source())?;
        if location != self.root
            || identity(&dir.dir_metadata().map_err(|_| stale_source())?) != self.root_id
            || !self.inventory.current(&dir, approved)
        {
            return Err(stale_source());
        }
        Ok(dir)
    }

    /// Re-read every byte. Only equality with the previously approved bytes
    /// allows reuse of their UTF-8, disclosure and content checks.
    pub fn guard(&self, original: &Original) -> Result<()> {
        if original.revision != self.revision || original.len() != self.entries.len() {
            return Err(stale_source());
        }
        let dir = self.current_root(Some(original))?;
        let mut buf = [0u8; 16 * 1024];
        // Both maps are ordered and have the same length. Compare
        // the keys too. Substitution can never pair a key with a different
        // body, and the common path does not need a tree lookup per file.
        let mut bodies = original.iter();
        let mut entries = self
            .entries
            .iter()
            .map(|(path, entry)| {
                let (parent, leaf) = path.rsplit_once('/').unwrap_or(("", path));
                (parent, leaf, path, entry)
            })
            .peekable();
        while let Some(&(parent, _, path, _)) = entries.peek() {
            // Validate the first path before resolving any components.
            valid_path(path).map_err(|_| stale_source())?;
            guard_siblings(&dir, parent, |folder| {
                while let Some((_, leaf, path, entry)) = entries.next_if(|e| e.0 == parent) {
                    let (approved_path, expected) = bodies.next().ok_or_else(stale_source)?;
                    if approved_path != path {
                        return Err(stale_source());
                    }
                    if let Some(slot) = &entry.deletion_slot {
                        let view = selection::observe_slot(&dir, path, slot)?;
                        if view.id != entry.id
                            || view.manifest != entry.manifest
                            || view.source != expected.as_ref()
                        {
                            return Err(stale_source());
                        }
                        continue;
                    }
                    if !entry.manifest.present {
                        let absent = selection::absent(&dir, path)?;
                        if absent.id != entry.id || absent.manifest != entry.manifest {
                            return Err(stale_source());
                        }
                        continue;
                    }
                    guard_file(folder, leaf, entry, expected, &mut buf)?;
                }
                Ok(())
            })
            .map_err(|_| stale_source())?;
        }
        Ok(())
    }

    /// Recovery, review and export reconstruct and validate all inputs afresh.
    pub fn revalidate(&self) -> Result<Files> {
        let dir = self.current_root(None)?;
        let mut current = Files::new();
        let mut total = 0;
        for (path, entry) in &self.entries {
            let view = if let Some(slot) = &entry.deletion_slot {
                selection::observe_slot(&dir, path, slot)
            } else if entry.manifest.present {
                read_selected(&dir, path)
            } else {
                selection::absent(&dir, path)
            }
            .map_err(|_| stale_source())?;
            if view.manifest != entry.manifest || view.id != entry.id {
                return Err(stale_source());
            }
            total += view.source.len();
            if total > self.inventory.byte_budget() {
                return Err(stale_source());
            }
            current.insert(path.clone(), view.source.into());
        }
        if self.version(&current)? != self.revision {
            return Err(stale_source());
        }
        Ok(current)
    }
    /// Observe an externally installed revision. Only a changed file can
    /// acquire a new identity. The complete postimage, unchanged neighbors
    /// and the originally selected directories must still match.
    pub(crate) fn postimage(&self, revision: &str) -> Result<(Files, String)> {
        self.observe_postimage(revision, None)
    }
    pub(crate) fn observe_postimage(
        &self,
        revision: &str,
        staged: Option<&BTreeMap<&str, FileHash>>,
    ) -> Result<(Files, String)> {
        let (location, dir) = root(&self.root).map_err(|_| stale_source())?;
        if location != self.root
            || identity(&dir.dir_metadata().map_err(|_| stale_source())?) != self.root_id
        {
            return Err(stale_source());
        }
        let mut current = Files::new();
        let mut total = 0;
        let mut identities = Vec::with_capacity(self.entries.len());
        let mut created = BTreeSet::new();
        let mut deleted = BTreeSet::new();
        for (path, entry) in &self.entries {
            let view = if let Some(slot) = &entry.deletion_slot {
                selection::observe_slot(&dir, path, slot)
            } else if entry.manifest.present {
                read_selected(&dir, path)
            } else {
                selection::observe_slot(&dir, path, &hex::encode(entry.id.0))
            }
            .map_err(|_| stale_source())?;
            if entry.removable() {
                if view.manifest.present {
                    if view.manifest != entry.manifest {
                        return Err(stale_source());
                    }
                } else {
                    deleted.insert(path.as_str());
                }
            }
            if view.manifest.present && view.manifest.mode != entry.manifest.mode
                || view.manifest == entry.manifest && view.id != entry.id
                || !entry.writable && view.manifest != entry.manifest
            {
                return Err(stale_source());
            }
            if !entry.manifest.present && view.manifest.present {
                if view.source.is_empty() {
                    return Err(stale_source());
                }
                created.insert(path.as_str());
            }
            if let Some(staged) = staged
                && staged.get(path.as_str())
                    != (view.manifest != entry.manifest).then_some(&view.id)
            {
                return Err(stale_source());
            }
            identities.push(view.id);
            total += view.source.len();
            if total > self.inventory.byte_budget() {
                return Err(stale_source());
            }
            current.insert(path.clone(), view.source.into());
        }
        if self.version(&current)? != revision
            || !self.inventory.postimage(&dir, &created, &deleted)
        {
            return Err(stale_source());
        }
        Ok((
            current,
            hash_json("bolt.postimage-identities/1", &identities),
        ))
    }
    pub fn for_guest<'a>(&self, files: &'a Files) -> std::borrow::Cow<'a, Files> {
        let missing = |path: &String, s: &str| !self.entries[path].present(s);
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
        self.describe(None)
    }
    pub fn current_paths(&self, files: &Files) -> Vec<serde_json::Value> {
        self.describe(Some(files))
    }
    fn describe(&self, files: Option<&Files>) -> Vec<serde_json::Value> {
        self.entries
            .iter()
            .map(|(p, e)| Self::describe_entry(p, e, files))
            .collect()
    }
    pub(crate) fn describe_entry(p: &str, e: &Entry, files: Option<&Files>) -> serde_json::Value {
        let body = files.and_then(|f| f.get(p));
        let mut path = serde_json::json!({"path":p,"editable":e.editable(),
                "bytes":body.map_or(e.manifest.bytes, |s|s.len()),
                "create":!e.manifest.present && body.is_none_or(|s|s.is_empty())});
        if e.removable() {
            path["deleted"] = serde_json::json!(body.is_some_and(|s| s.is_empty()));
            path["deletable"] = serde_json::json!(body.is_none_or(|s| !s.is_empty()));
        }
        path
    }
}

#[test]
fn selected_name_and_handle_have_the_same_identity_on_every_host() {
    let tmp = tempfile::tempdir().unwrap();
    let (_, dir) = root(tmp.path()).unwrap();
    let path = tmp.path().join("source.py");
    fs::write(&path, b"pass").unwrap();
    let (pin, opened) = checked_leaf(&dir, "source.py", 4).unwrap();
    let named = dir.symlink_metadata("source.py").unwrap();
    assert!(regular_leaf(&named, 4));
    assert!(!regular_leaf(&named, 3));
    assert_eq!(identity(&named), identity(&opened));
    assert_eq!(named.nlink(), opened.nlink());
    fs::rename(&path, tmp.path().join("saved.py")).unwrap();
    fs::write(&path, b"pass").unwrap();
    let second = dir.symlink_metadata("source.py").unwrap();
    assert_ne!(identity(&second), identity(&opened));
    assert_eq!(identity(&pin.metadata().unwrap()), identity(&opened));
}

#[cfg(all(test, unix))]
mod live_tests {
    use super::*;
    use std::os::unix::fs::symlink;

    #[test]
    fn the_final_lookup_catches_changes_inside_a_read() {
        for change in ["replace", "link", "symlink", "truncate", "rewrite"] {
            let tmp = tempfile::tempdir().unwrap();
            let (_, dir) = root(tmp.path()).unwrap();
            let path = tmp.path().join("view.ts");
            let other = tmp.path().join("other.ts");
            fs::write(&path, b"original").unwrap();
            let result = stable_read(&dir, "view.ts", FILE_CAP, |file, _| {
                let mut bytes = [0u8; 8];
                file.read_exact(&mut bytes)?;
                match change {
                    "replace" => {
                        fs::rename(&path, &other)?;
                        fs::write(&path, bytes)?;
                    }
                    "link" => fs::hard_link(&path, &other)?,
                    "symlink" => {
                        fs::rename(&path, &other)?;
                        symlink(&other, &path)?;
                    }
                    "truncate" => fs::write(&path, b"new")?,
                    // A different mtime is forced even on coarse filesystems.
                    "rewrite" => {
                        fs::write(&path, b"replaced")?;
                        fs::File::options()
                            .write(true)
                            .open(&path)?
                            .set_modified(std::time::SystemTime::UNIX_EPOCH)?;
                    }
                    _ => unreachable!(),
                }
                Ok(bytes)
            });
            assert!(result.is_err(), "accepted {change}");
        }
    }

    #[test]
    fn shared_directory_is_resolved_again_before_a_guard_returns() {
        for change in ["replace", "symlink", "repository"] {
            let tmp = tempfile::tempdir().unwrap();
            let (_, dir) = root(tmp.path()).unwrap();
            let src = tmp.path().join("src");
            let saved = tmp.path().join("saved");
            fs::create_dir_all(src.join("views")).unwrap();
            let result = guard_siblings(&dir, "src/views", |_| {
                match change {
                    "replace" => {
                        fs::rename(&src, &saved).unwrap();
                        fs::create_dir_all(src.join("views")).unwrap();
                    }
                    "symlink" => {
                        fs::rename(&src, &saved).unwrap();
                        symlink(&saved, &src).unwrap();
                    }
                    "repository" => fs::create_dir(src.join(".git")).unwrap(),
                    _ => unreachable!(),
                }
                Ok(())
            });
            assert!(result.is_err(), "accepted {change}");
        }
    }
}

/// Run the same preflight for every changed file before recording a
/// write intent, and again on the pinned parent just before staging.
#[cfg(any(target_os = "linux", target_os = "macos"))]
fn with_install_target<T>(
    scope: &Scope,
    path: &str,
    action: impl FnOnce(&Dir, &str, Metadata) -> Result<T>,
) -> Result<T> {
    let dir = scope.current_root(None)?;
    let entry = &scope.entries[path];
    let permissions = entry.manifest.mode;
    if !entry.editable()
        || !entry.manifest.present
        || permissions & !0o777 != 0
        || permissions & 0o200 == 0
    {
        return Err(Problem::blocked("This file requires manual installation."));
    }
    with_selected(&dir, path, |folder, leaf| {
        // Replacing an inode can silently discard ACLs or extended attributes.
        // Refuse files whose metadata the staged copy cannot preserve.
        use std::os::fd::AsRawFd;
        let (preimage, meta) = checked_leaf(folder, leaf, FILE_CAP)?;
        // SAFETY: the descriptor stays open. A zero length asks only for the
        // size of the attribute list and never dereferences the null pointer.
        #[cfg(target_os = "linux")]
        let attributes = unsafe { libc::flistxattr(preimage.as_raw_fd(), std::ptr::null_mut(), 0) };
        #[cfg(target_os = "macos")]
        let attributes =
            unsafe { libc::flistxattr(preimage.as_raw_fd(), std::ptr::null_mut(), 0, 0) };
        if attributes != 0 || file_identity(meta.dev(), meta.ino()) != entry.id {
            return Err(Problem::blocked(
                "File identity or extended metadata requires manual installation.",
            ));
        }
        action(folder, leaf, meta)
    })
}

#[cfg(any(target_os = "linux", target_os = "macos"))]
pub(crate) fn can_install(scope: &Scope, path: &str) -> Result<()> {
    with_install_target(scope, path, |_, _, _| Ok(()))
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
pub(crate) fn can_install(_: &Scope, _: &str) -> Result<()> {
    Err(Problem::blocked(
        "Direct installation requires a supported atomic file exchange.",
    ))
}

/// Swap a staged sibling with the selected file so a competing save never
/// disappears under an unconditional rename. Check the displaced inode too.
#[cfg(any(target_os = "linux", target_os = "macos"))]
pub(crate) fn install(
    scope: &Scope,
    path: &str,
    old: &str,
    new: &str,
    check: impl Fn() -> Result<()>,
) -> Result<FileHash> {
    use cap_std::fs::MetadataExt as NativeMetadata;
    use cap_std::fs::PermissionsExt;
    use std::io::Write;
    #[cfg(target_os = "macos")]
    use std::os::fd::AsRawFd;
    let entry = &scope.entries[path];
    let permissions = entry.manifest.mode;
    with_install_target(scope, path, |folder, leaf, meta| {
        let tmp = format!("nymcode-{}.tmp", crate::store::id()?);
        let mut file = crate::store::create_file(folder, &tmp, false)?;
        let write =
            || Problem::recovery(format!("Check {path} and sibling {tmp} before continuing."));
        let destination = file.metadata().map_err(|_| write())?;
        if NativeMetadata::uid(&destination) != NativeMetadata::uid(&meta)
            || NativeMetadata::gid(&destination) != NativeMetadata::gid(&meta)
        {
            let _ = folder.remove_file(&tmp);
            return Err(Problem::blocked("Cannot preserve file ownership."));
        }
        file.write_all(new.as_bytes())
            .and_then(|_| file.set_permissions(cap_std::fs::Permissions::from_mode(permissions)))
            .and_then(|_| file.sync_all())
            .map_err(|_| write())?;
        let matches_old = |name: &str| {
            read_text(folder, name, FILE_CAP)
                .is_ok_and(|(text, id, m)| text == old && id == entry.id && m == permissions)
        };
        let staged = read_text(folder, &tmp, FILE_CAP)?;
        let matches_new = |name: &str| {
            read_text(folder, name, FILE_CAP)
                .is_ok_and(|v| v == staged && v.0 == new && v.2 == permissions)
        };
        let swap = || {
            #[cfg(target_os = "linux")]
            {
                use rustix::fs::{RenameFlags, renameat_with};
                renameat_with(folder, leaf, folder, tmp.as_str(), RenameFlags::EXCHANGE).is_ok()
            }
            #[cfg(target_os = "macos")]
            {
                use std::ffi::CString;
                let a = CString::new(leaf).unwrap();
                let b = CString::new(tmp.as_str()).unwrap();
                // SAFETY: names and directory descriptor live through the call.
                unsafe {
                    libc::renameatx_np(
                        folder.as_raw_fd(),
                        a.as_ptr(),
                        folder.as_raw_fd(),
                        b.as_ptr(),
                        libc::RENAME_SWAP,
                    ) == 0
                }
            }
        };
        if !matches_old(leaf) || !matches_new(&tmp) || check().is_err() || !swap() {
            if matches_new(&tmp) {
                let _ = folder.remove_file(&tmp);
            }
            return Err(write());
        }
        if !matches_old(&tmp) {
            if matches_new(leaf) {
                let _ = swap();
            }
            return Err(write());
        }
        if !matches_new(leaf) {
            return Err(write());
        }
        folder.remove_file(&tmp).map_err(|_| write())?;
        crate::store::sync_dir(folder)?;
        Ok(staged.1)
    })
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
pub(crate) fn install(
    _: &Scope,
    _: &str,
    _: &str,
    _: &str,
    _: impl Fn() -> Result<()>,
) -> Result<FileHash> {
    Err(Problem::blocked(
        "Direct installation requires a supported atomic file exchange.",
    ))
}

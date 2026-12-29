//! Targeted, read-only host I/O for an explicitly authorized Sandboxed chat.
//! Paths are data. Start each traversal from the local volume root and open
//! one ordinary child at a time. Nothing here changes the working directory,
//! follows a source link, installs a file or derives authority from a path.
use super::*;
use serde_json::{Value, json};
use std::path::Component;

const MAX_PATH: usize = 4096;
const MAX_DEPTH: usize = 64;
const MAX_ENTRIES: usize = 65_536;
const DIRECTORY_BYTES: usize = 512 * 1024;
const VIEW_BYTES: usize = 12 * 1024;

fn denied() -> Problem {
    Problem::blocked(
        "Choose a visible source file or folder outside system and private storage. Links and special files are unavailable.",
    )
}

fn text(path: &Path) -> Result<&str> {
    path.to_str()
        .filter(|s| s.len() <= MAX_PATH)
        .ok_or_else(denied)
}

// A path supplied by chat may be relative to the project, its ancestors
// or home. Do not erase a named directory followed by '..'. It might be
// a symlink and the spelling would then have two different meanings.
pub(crate) fn resolve(project: &Path, deny: &Path, name: &str) -> Result<PathBuf> {
    if name.is_empty()
        || name.len() > MAX_PATH
        || name.starts_with("//")
        || name.starts_with(r"\\") && !cfg!(windows)
    {
        return Err(denied());
    }
    safe_text(name)?;
    let input = Path::new(name);
    let (mut path, tail) = if let Ok(rest) = input.strip_prefix("~") {
        (
            std::env::home_dir()
                .filter(|p| p.is_absolute())
                .ok_or_else(denied)?,
            rest,
        )
    } else if input.is_absolute() {
        let root = volume(input)?;
        (
            root.to_owned(),
            input.strip_prefix(root).map_err(|_| denied())?,
        )
    } else {
        (project.to_owned(), input)
    };
    let mut named = false;
    for part in tail.components() {
        match part {
            Component::CurDir => (),
            Component::ParentDir if !named && path.pop() => (),
            Component::Normal(part) => {
                if !part.to_str().is_some_and(component_ok) {
                    return Err(denied());
                }
                path.push(part);
                named = true;
            }
            _ => return Err(denied()),
        }
    }
    #[cfg(windows)]
    {
        // Match source::root's canonical local drive prefix. A sibling
        // requested as C:\src and again by a relative path must identify
        // the same private copy. Never canonicalize through an input link.
        use std::path::Prefix;
        let disk = volume(&path)?;
        let Some(Component::Prefix(prefix)) = disk.components().next() else {
            return Err(denied());
        };
        let (Prefix::Disk(letter) | Prefix::VerbatimDisk(letter)) = prefix.kind() else {
            return Err(denied());
        };
        let mut full = PathBuf::from(format!(
            r"\\?\{}:\",
            char::from(letter.to_ascii_uppercase())
        ));
        for part in path.strip_prefix(disk).map_err(|_| denied())?.components() {
            let Component::Normal(normal) = part else {
                return Err(denied());
            };
            if !normal.to_str().is_some_and(component_ok) {
                return Err(denied());
            }
            full.push(normal);
        }
        path = full;
    }
    let selected = locate(&path, deny)?;
    if selected.file.is_some() && (name.ends_with(std::path::is_separator) || name.ends_with("/."))
    {
        return Err(denied());
    }
    Ok(path)
}

fn volume(path: &Path) -> Result<&Path> {
    let root = path
        .ancestors()
        .last()
        .filter(|p| p.is_absolute())
        .ok_or_else(denied)?;
    #[cfg(windows)]
    {
        // Reject UNC paths, devices, relative drives and mapped network
        // volumes before opening a directory. Internally selected Windows
        // projects may have a canonical verbatim disk prefix.
        use std::path::Prefix;
        let Some(Component::Prefix(prefix)) = root.components().next() else {
            return Err(denied());
        };
        let (Prefix::Disk(letter) | Prefix::VerbatimDisk(letter)) = prefix.kind() else {
            return Err(denied());
        };
        #[link(name = "kernel32")]
        unsafe extern "system" {
            fn GetDriveTypeW(root: *const u16) -> u32;
        }
        let drive = [letter as u16, b':' as u16, b'\\' as u16, 0];
        // SAFETY: a live, NUL-terminated UTF-16 drive root. Only removable,
        // fixed and RAM disks qualify, never an unknown or remote volume.
        if !matches!(unsafe { GetDriveTypeW(drive.as_ptr()) }, 2 | 3 | 6) {
            return Err(denied());
        }
    }
    Ok(root)
}

fn eligible(name: &str, first: bool) -> bool {
    if selection::omitted(name)
        || !component_ok(name)
        || safe_text(name).is_err()
        || valid_path(&format!("{name}/file.py")).is_err()
    {
        return false;
    }
    let lower = name.to_ascii_lowercase();
    if first
        && matches!(
            lower.as_str(),
            "bin"
                | "boot"
                | "dev"
                | "etc"
                | "lib"
                | "lib32"
                | "lib64"
                | "proc"
                | "run"
                | "sbin"
                | "sys"
                | "usr"
                | "var"
                | "system"
                | "applications"
                | "windows"
                | "program files"
                | "program files (x86)"
                | "programdata"
                | "system volume information"
        )
    {
        return false;
    }
    !matches!(
        lower.as_str(),
        "appdata" | "library" | "keychains" | "system32" | "ssh" | "gnupg" | "keyrings" | "private"
    ) && !lower.contains("secret")
        && !lower.contains("password")
        && !lower.contains("api_key")
        && !lower.contains("api-key")
        && !lower.contains("apikey")
        && !lower.split(['-', '_', '.', ' ']).any(|word| {
            matches!(
                word,
                "private" | "token" | "tokens" | "keychain" | "keystore" | "passwd" | "oauth"
            )
        })
        && !lower.starts_with("id_rsa")
        && !lower.starts_with("id_ed25519")
        && !matches!(
            lower.split('.').next().unwrap_or(""),
            "auth" | "wallet" | "shadow" | "env"
        )
}

fn visible(meta: &Metadata) -> bool {
    #[cfg(windows)]
    if cap_std::fs::MetadataExt::file_attributes(meta) & (0x2 | 0x4 | 0x400 | 0x1000) != 0 {
        // Hidden, system, reparse point or offline placeholder.
        return false;
    }
    !meta.is_symlink()
}

type Identity = (u64, u64);

fn key(meta: &Metadata) -> Identity {
    (meta.dev(), meta.ino())
}

// The caller's private state directory is never a traversal root. Compare
// components before touching a requested name. On Unix also check identities
// from lstat, so an alias of an existing state directory is excluded.
struct Excluded<'a> {
    deny: &'a Path,
    id: Option<Identity>,
}

impl<'a> Excluded<'a> {
    fn new(deny: &'a Path) -> Result<Self> {
        if !deny.is_absolute() || deny.components().any(|c| c == Component::ParentDir) {
            return Err(denied());
        }
        #[cfg(unix)]
        let id = match fs::symlink_metadata(deny) {
            Ok(m) if m.is_dir() && !m.is_symlink() => Some((m.dev(), m.ino())),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
            _ => return Err(denied()),
        };
        #[cfg(windows)]
        let id = None;
        Ok(Self { deny, id })
    }

    fn contains(&self, path: &Path) -> bool {
        let mut current = path.components();
        self.deny.components().all(|part| {
            let Some(here) = current.next() else {
                return false;
            };
            #[cfg(windows)]
            if let (Component::Prefix(a), Component::Prefix(b)) = (part, here) {
                use std::path::Prefix;
                let disk = |p| match p {
                    Prefix::Disk(d) | Prefix::VerbatimDisk(d) => Some(d.to_ascii_lowercase()),
                    _ => None,
                };
                return disk(a.kind()) == disk(b.kind());
            }
            here.as_os_str().eq_ignore_ascii_case(part.as_os_str())
        })
    }
}

struct Target<'a> {
    dir: Dir,
    dir_id: Identity,
    file: Option<Stamp>,
    excluded: Excluded<'a>,
}

impl Target<'_> {
    fn recheck(&self, path: &Path) -> Result<()> {
        let fresh = locate(path, self.excluded.deny).map_err(|_| stale_source())?;
        if fresh.dir_id != self.dir_id
            || fresh.file != self.file
            || fresh.excluded.id != self.excluded.id
        {
            return Err(stale_source());
        }
        Ok(())
    }
}

fn locate<'a>(path: &Path, deny: &'a Path) -> Result<Target<'a>> {
    safe_text(text(path)?)?;
    let excluded = Excluded::new(deny)?;
    if excluded.contains(path) {
        return Err(denied());
    }
    let root = volume(path)?;
    let tail = path.strip_prefix(root).map_err(|_| denied())?;
    let mut parts = tail.components().enumerate().peekable();
    if parts.peek().is_none() {
        return Err(denied());
    }
    let mut dir = Dir::open_ambient_dir(root, ambient_authority()).map_err(|_| denied())?;
    let mut dir_id = key(&dir.dir_metadata().map_err(|_| denied())?);
    let mut file = None;
    while let Some((depth, part)) = parts.next() {
        let Component::Normal(part) = part else {
            return Err(denied());
        };
        let name = part.to_str().ok_or_else(denied)?;
        if depth >= MAX_DEPTH || !eligible(name, depth == 0) {
            return Err(denied());
        }
        let meta = dir.symlink_metadata(part).map_err(|_| denied())?;
        if !visible(&meta) || Some(key(&meta)) == excluded.id {
            return Err(denied());
        }
        if !meta.is_dir() {
            // Scope::guard requires a named containing folder.
            if depth == 0 || parts.peek().is_some() || !regular_leaf(&meta, FILE_CAP) {
                return Err(denied());
            }
            valid_path(name)?;
            file = Some(stamp(&meta)?);
            break;
        }
        let child = dir.open_dir_nofollow(part).map_err(|_| denied())?;
        let actual = child.dir_metadata().map_err(|_| denied())?;
        if !actual.is_dir() || !visible(&actual) || key(&actual) != key(&meta) {
            return Err(stale_source());
        }
        #[cfg(target_os = "linux")]
        {
            use rustix::fs::{NFS_SUPER_MAGIC, PROC_SUPER_MAGIC, fstatfs};
            // Also reject proc, sysfs, automounters and common network
            // filesystems mounted beneath a different name.
            let ty = fstatfs(&child).map_err(|_| denied())?.f_type;
            const SYSFS: u32 = 0x6265_6572;
            const AUTOFS: u32 = 0x0187;
            const CIFS: u32 = 0xff53_4d42;
            const SMB2: u32 = 0xfe53_4d42;
            if matches!(ty, PROC_SUPER_MAGIC | NFS_SUPER_MAGIC)
                || matches!(ty as u32, SYSFS | AUTOFS | CIFS | SMB2)
            {
                return Err(denied());
            }
        }
        dir_id = key(&actual);
        dir = child;
    }
    Ok(Target {
        dir,
        dir_id,
        file,
        excluded,
    })
}

/// A search holds its own validated root through a single pass. Reopening a
/// subdirectory verifies the entire path and its binding to the held handle.
/// Never treat a normal in-project grant as an external search permission.
pub(super) struct Folder<'a> {
    pub root: &'a Path,
    target: Target<'a>,
    depth: usize,
}

impl<'a> Folder<'a> {
    pub fn bind(root: &'a Path, deny: &'a Path) -> Result<Self> {
        let target = locate(root, deny)?;
        if target.file.is_some() {
            return Err(Problem::blocked("Choose a folder to search."));
        }
        let depth = root
            .strip_prefix(volume(root)?)
            .map_err(|_| denied())?
            .components()
            .count();
        Ok(Self {
            root,
            target,
            depth,
        })
    }

    pub fn dir(&self) -> &Dir {
        &self.target.dir
    }

    pub fn current(&self) -> Result<()> {
        self.target.recheck(self.root)
    }

    pub fn directory(&self, prefix: &str, meta: &Metadata) -> Result<()> {
        if prefix == "." {
            return Ok(());
        }
        let target = locate(&self.root.join(prefix), self.target.excluded.deny)?;
        if target.file.is_some()
            || target.dir_id != key(meta)
            || target.excluded.id != self.target.excluded.id
        {
            return Err(stale_source());
        }
        Ok(())
    }

    pub fn member(&self, prefix: &str, name: &str, count: usize) -> Result<bool> {
        if count > MAX_ENTRIES {
            return Err(Problem::exhausted(
                "Choose a smaller folder. Search exceeds 65,536 entries.",
            ));
        }
        if !eligible(name, false) {
            return Ok(false);
        }
        let mut path = self.root.to_owned();
        let mut depth = self.depth;
        if prefix != "." {
            path.push(prefix);
            depth += prefix.split('/').count();
        }
        path.push(name);
        if depth >= MAX_DEPTH || self.target.excluded.contains(&path) {
            return Ok(false);
        }
        safe_text(text(&path)?)?;
        Ok(true)
    }

    pub fn file(&self, meta: &Metadata) -> Result<()> {
        if !visible(meta) {
            return Err(denied());
        }
        self.file_key(key(meta))
    }

    /// Linux worker admission already requires a regular non-link file.
    /// Apply the private identity check before any of its bytes are read.
    pub(super) fn file_key(&self, identity: (u64, u64)) -> Result<()> {
        if self.target.excluded.id == Some(identity) {
            return Err(denied());
        }
        Ok(())
    }
}

/// Seal one source on the very handle checked during traversal. A permission
/// to stage an edit is bounded by the role of the *whole* path, even though
/// the resulting one-file scope uses a basename.
pub(crate) fn open(path: &Path, deny: &Path, writable: bool) -> Result<(Scope, Original)> {
    let target = locate(path, deny)?;
    let expected = target.file.as_ref().ok_or_else(denied)?;
    let name = path
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(denied)?;
    let writable = writable
        && !path
            .components()
            .any(|part| part.as_os_str().to_str().and_then(protected_role).is_some());
    let mut grant = Approval::default();
    grant.add(if writable { "file" } else { "read" }, name)?;
    let inventory = grant.select(&target.dir, false)?.inventory;
    let view = read_selected(&target.dir, name)?;
    if view.id != file_identity(expected.device, expected.inode)
        || view.manifest.mode != expected.mode
    {
        return Err(stale_source());
    }
    target.recheck(path)?;
    let root = path.parent().ok_or_else(denied)?.to_owned();
    let mut scope = Scope {
        root,
        root_id: directory_id(&target.dir)?,
        inventory,
        entries: BTreeMap::from([(
            name.to_owned(),
            Entry {
                manifest: view.manifest,
                id: view.id,
                writable,
                deletion_slot: None,
            },
        )]),
        revision: String::new(),
    };
    scope.revision = scope.hash_nodes(&SealedNodes(&scope.entries));
    let original = Original {
        revision: scope.revision.clone(),
        files: BTreeMap::from([(name.to_owned(), view.source.into())]),
    };
    Ok((scope, original))
}

fn listing_full() -> Problem {
    Problem::exhausted("Folder listing exceeds its limit. Request a narrower name or folder.")
}

// One selection boundary for model directory views and local completion.
// Neither path follows a link or opens a candidate file for reading.
fn visible_name(path: &Path, target: &Target<'_>, mut name: String) -> Option<String> {
    if !eligible(&name, false) {
        return None;
    }
    let candidate = path.join(&name);
    if target.excluded.contains(&candidate) || text(&candidate).and_then(safe_text).is_err() {
        return None;
    }
    let Ok(meta) = target.dir.symlink_metadata(&name) else {
        return None;
    };
    if !visible(&meta) || Some(key(&meta)) == target.excluded.id {
        return None;
    }
    if meta.is_dir() {
        name.push('/');
    } else if !regular_leaf(&meta, FILE_CAP) || valid_path(&name).is_err() {
        return None;
    }
    Some(name)
}

fn visit_names(
    path: &Path,
    target: &Target<'_>,
    clock: Option<&crate::runtime::Clock>,
    mut visit: impl FnMut(String) -> Result<()>,
) -> Result<()> {
    let before = stamp(&target.dir.dir_metadata().map_err(|_| denied())?)?;
    for (index, item) in target.dir.entries().map_err(|_| denied())?.enumerate() {
        if index >= MAX_ENTRIES {
            return Err(listing_full());
        }
        if let Some(clock) = clock
            && index.is_multiple_of(64)
        {
            clock.guard()?;
        }
        let Ok(name) = item.map_err(|_| stale_source())?.file_name().into_string() else {
            continue;
        };
        visit(name)?;
    }
    if stamp(&target.dir.dir_metadata().map_err(|_| denied())?)? != before {
        return Err(stale_source());
    }
    target.recheck(path)?;
    Ok(())
}

pub(crate) fn suggestions(
    path: &Path,
    deny: &Path,
    prefix: &str,
    clock: &crate::runtime::Clock,
) -> Result<(Vec<String>, bool)> {
    const KEEP: usize = 8;
    safe_text(prefix)?;
    let target = locate(path, deny)?;
    if target.file.is_some()
        || path
            .strip_prefix(volume(path)?)
            .map_err(|_| denied())?
            .components()
            .count()
            >= MAX_DEPTH
    {
        return Err(denied());
    }
    let mut names: Vec<String> = Vec::with_capacity(KEEP);
    let mut more = false;
    visit_names(path, &target, Some(clock), |name| {
        // A directory suffix can only move this name later in byte order.
        // Once nine eligible rows exist, an uninspected name after the
        // eighth cannot change the page or its 'more' bit. Never use an
        // excluded entry to decide either. Keep scanning for earlier names.
        if !name.starts_with(prefix) || (more && name > names[KEEP - 1]) {
            return Ok(());
        }
        let Some(name) = visible_name(path, &target, name) else {
            return Ok(());
        };
        // Only offer names that can be represented losslessly in @ syntax.
        if !name
            .chars()
            .all(|c| c.is_alphanumeric() || matches!(c, '_' | '-' | '.' | '/' | '~' | ' '))
        {
            return Ok(());
        }
        let at = match names.binary_search(&name) {
            Ok(_) => return Err(stale_source()),
            Err(at) => at,
        };
        if names.len() == KEEP {
            more = true;
            if at == KEEP {
                return Ok(());
            }
            names.pop();
        }
        names.insert(at, name);
        Ok(())
    })?;
    clock.guard()?;
    Ok((names, more))
}

/// List one directory only. Never read bodies to populate a listing. A
/// later explicit inspection independently verifies text and permissions.
pub(crate) fn list(
    path: &Path,
    deny: &Path,
    start: usize,
    end: usize,
    query: &str,
) -> Result<Option<Value>> {
    let target = locate(path, deny)?;
    if target.file.is_some() {
        return Ok(None);
    }
    let start = start.max(1);
    let end = if end == 0 {
        start.saturating_add(99)
    } else {
        end
    };
    if end < start || end - start >= 200 || query.len() > 256 {
        return Err(Problem::partial(
            "Inspect up to 200 names with a short search literal.",
        ));
    }
    safe_text(query)?;
    let mut names = Vec::new();
    let mut bytes = 0usize;
    visit_names(path, &target, None, |name| {
        if let Some(name) = visible_name(path, &target, name)
            && name.contains(query)
        {
            bytes += name.len() + size_of::<String>();
            if bytes > DIRECTORY_BYTES {
                return Err(listing_full());
            }
            names.push(name);
        }
        Ok(())
    })?;
    names.sort_unstable();
    let mut rows = String::new();
    let mut more = false;
    for (index, name) in names.iter().enumerate().skip(start - 1) {
        if index >= end || rows.len() + name.len() + 1 > VIEW_BYTES {
            more = true;
            break;
        }
        rows.push_str(name);
        rows.push('\n');
    }
    safe_text(&rows)?;
    Ok(Some(
        json!({"path":path,"directory":true,"text":rows,"more":more}),
    ))
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};

    fn fixture() -> (tempfile::TempDir, PathBuf, PathBuf, PathBuf) {
        let temp = tempfile::Builder::new()
            .prefix("nymcode-across-")
            .tempdir_in("/tmp")
            .unwrap();
        let project = temp.path().join("app");
        let peer = temp.path().join("tools");
        let state = temp.path().join("history");
        for p in [&project, &peer, &state] {
            fs::create_dir(p).unwrap();
            fs::write(p.join("add.py"), b"x=1\n").unwrap();
        }
        (temp, project, peer, state)
    }

    #[test]
    fn early_name_filter_keeps_the_exact_first_eight_and_more_bit() {
        use crate::runtime::{Clock, Limits};
        use std::sync::{Arc, atomic::AtomicBool};
        let (_temp, _, peer, state) = fixture();
        let clock = Clock::new(Limits::new(8, 1024), Arc::new(AtomicBool::new(false)));
        // Prefix ties reverse order when a directory gets its slash.
        for name in ["p", "p1", "p2", "p1a", "p10"] {
            fs::create_dir(peer.join(name)).unwrap();
        }
        fs::write(peer.join("p.rs"), "visible").unwrap();
        fs::write(peer.join("p1.rs"), "visible").unwrap();
        for n in 0..120 {
            let i = 97 * n % 120;
            fs::write(peer.join(format!("p{i:03}.ts")), "small").unwrap();
            if n % 9 == 4 {
                fs::write(peer.join(format!("p{i:03}-secret.ts")), "omitted").unwrap();
            }
        }
        for i in 0..8 {
            fs::write(peer.join(format!("only{i}.js")), "body").unwrap();
        }
        fs::write(peer.join("only9-private.js"), "excluded").unwrap();
        symlink(peer.join("p.rs"), peer.join("onlyX.ts")).unwrap();
        let view = list(&peer, &state, 1, 200, "").unwrap().unwrap();
        assert_eq!(view["more"], false);
        for prefix in [
            "", "p", "p0", "p08", "p1", "p11", "p119", "p2", "only", "absent",
        ] {
            let expected: Vec<_> = view["text"]
                .as_str()
                .unwrap()
                .lines()
                .filter(|s| s.starts_with(prefix))
                .collect();
            let (actual, more) = suggestions(&peer, &state, prefix, &clock).unwrap();
            assert_eq!(actual, expected[..expected.len().min(8)], "{prefix}");
            assert_eq!(more, expected.len() > 8, "{prefix}");
        }
    }

    #[test]
    fn completion_shows_only_eligible_names_with_a_bounded_sorted_prefix() {
        use crate::runtime::{Clock, Limits};
        use std::sync::{Arc, atomic::AtomicBool};
        let (_temp, _, peer, state) = fixture();
        let clock = Clock::new(Limits::new(5, 1024), Arc::new(AtomicBool::new(false)));
        for i in (0..11).rev() {
            fs::write(peer.join(format!("item{i:02}.rs")), "body").unwrap();
        }
        fs::write(peer.join("item-secret.py"), "ignored").unwrap();
        fs::write(peer.join("item-private.py"), "ignored").unwrap();
        fs::write(peer.join(".env"), "ignored").unwrap();
        fs::write(peer.join("item-oversize.py"), vec![b' '; FILE_CAP + 1]).unwrap();
        symlink(peer.join("add.py"), peer.join("item-link.py")).unwrap();
        fs::create_dir(peer.join("item A")).unwrap();
        let (names, more) = suggestions(&peer, &state, "item", &clock).unwrap();
        assert!(more);
        assert_eq!(
            names,
            [
                "item A/",
                "item00.rs",
                "item01.rs",
                "item02.rs",
                "item03.rs",
                "item04.rs",
                "item05.rs",
                "item06.rs"
            ]
        );
        let (names, more) = suggestions(&peer, &state, "item1", &clock).unwrap();
        assert!(!more);
        assert_eq!(names, ["item10.rs"]);
        assert!(
            suggestions(&peer, &state, "item-", &clock)
                .unwrap()
                .0
                .is_empty()
        );
        assert!(
            suggestions(&peer, &state, ".", &clock)
                .unwrap()
                .0
                .is_empty()
        );
        let stopped = Clock::new(Limits::new(5, 1024), Arc::new(AtomicBool::new(true)));
        assert!(suggestions(&peer, &state, "item", &stopped).is_err());
    }

    #[test]
    fn resolves_relative_absolute_and_sibling_paths_with_single_member_identity() {
        let (_temp, project, peer, deny) = fixture();
        let file = peer.join("add.py");
        assert_eq!(
            resolve(&project, &deny, "./add.py").unwrap(),
            project.join("add.py")
        );
        assert_eq!(resolve(&project, &deny, "../tools/add.py").unwrap(), file);
        assert_eq!(
            resolve(&project, &deny, text(&file).unwrap()).unwrap(),
            file
        );
        assert!(list(&file, &deny, 1, 0, "").unwrap().is_none());
        let (scope, original) = open(&file, &deny, true).unwrap();
        assert_eq!(scope.root, peer);
        assert_eq!(scope.entries.len(), 1);
        assert!(scope.entries["add.py"].editable());
        assert_eq!(&*original["add.py"], "x=1\n");
        scope.guard(&original).unwrap();
        assert_eq!(scope, open(&file, &deny, true).unwrap().0);
        assert!(!open(&file, &deny, false).unwrap().0.entries["add.py"].editable());
        fs::write(peer.join("new.py"), "x=1\n").unwrap();
        fs::rename(peer.join("new.py"), &file).unwrap();
        assert!(scope.guard(&original).is_err());
        assert_ne!(scope, open(&file, &deny, true).unwrap().0);
    }

    #[test]
    fn protected_roles_include_ancestor_components_and_ignore_case() {
        let (_temp, _project, peer, deny) = fixture();
        for name in [
            "package.json",
            "build.rs",
            "Makefile",
            "Tests/name.py",
            "src/GENERATED/data.ts",
            "demo.test.ts",
        ] {
            let file = peer.join(name);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(&file, "test\n").unwrap();
            let (scope, original) = open(&file, &deny, true).unwrap();
            assert!(scope.entries.values().all(|entry| !entry.editable()));
            scope.guard(&original).unwrap();
        }
    }

    #[test]
    fn denies_private_names_state_devices_special_files_and_links() {
        let (temp, project, peer, deny) = fixture();
        symlink(&peer, project.join("shortcut")).unwrap();
        symlink(peer.join("add.py"), project.join("linked.py")).unwrap();
        fs::hard_link(peer.join("add.py"), project.join("alias.py")).unwrap();
        let _socket = std::os::unix::net::UnixListener::bind(peer.join("stream.py")).unwrap();
        fs::write(peer.join("mode.py"), "abc").unwrap();
        fs::set_permissions(peer.join("mode.py"), fs::Permissions::from_mode(0o4600)).unwrap();
        for name in [
            "token.json",
            "login-token.txt",
            "service.api_key.json",
            "id_rsa.txt",
            "key.pem",
            "sample.Credentials.json",
            "auth.json",
            "data.dat",
            "secrets.py",
            ".env.py",
            "bad\nname.py",
            "Private/data.py",
            "target/generated.py",
            "node_modules/main.js",
        ] {
            let file = peer.join(name);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(&file, "ok").unwrap();
        }
        for name in [
            "shortcut/add.py",
            "shortcut/../add.py",
            "linked.py",
            "alias.py",
            "../history/add.py",
            "../history",
            "/proc/self/status",
            "/dev/null",
            "/etc",
            "/sys",
            "/",
            "add.py/",
        ] {
            assert!(resolve(&project, &deny, name).is_err(), "{name}");
        }
        let listing = list(&peer, &deny, 1, 0, "").unwrap().unwrap();
        assert_eq!(listing["text"], "");
        for file in fs::read_dir(&peer).unwrap().flatten() {
            assert!(open(&file.path(), &deny, true).is_err());
        }
        assert!(open(&deny.join("add.py"), &deny, true).is_err());
        assert!(list(&deny, &deny, 1, 0, "").is_err());
        assert!(list(&project.join("../history"), &deny, 1, 0, "").is_err());
        let parent = list(temp.path(), &deny, 0, 0, "").unwrap().unwrap();
        assert_eq!(parent["text"], "app/\ntools/\n");
    }

    #[test]
    fn listing_pages_are_bounded_and_never_disclose_file_bodies() {
        let (_temp, _, peer, deny) = fixture();
        fs::write(peer.join("next.py"), "other").unwrap();
        fs::create_dir(peer.join("pkg")).unwrap();
        fs::write(peer.join("unsafe.py"), b"password=example\n").unwrap();
        assert!(open(&peer.join("unsafe.py"), &deny, true).is_err());
        let first = list(&peer, &deny, 1, 2, "").unwrap().unwrap();
        assert_eq!(first["text"], "add.py\nnext.py\n");
        assert_eq!(first["more"], true);
        let second = list(&peer, &deny, 3, 0, "").unwrap().unwrap();
        assert_eq!(second["text"], "pkg/\nunsafe.py\n");
        assert_eq!(second["more"], false);
        let matched = list(&peer, &deny, 1, 0, "next").unwrap().unwrap();
        assert_eq!(matched["text"], "next.py\n");
        assert!(list(&peer, &deny, 1, 201, "").is_err());
        assert!(list(&peer, &deny, 7, 2, "").is_err());
        assert!(list(&peer, &deny, 1, 0, &"a".repeat(257)).is_err());
    }

    #[test]
    fn revalidation_fails_when_an_ancestor_becomes_an_alias() {
        let (temp, _, peer, deny) = fixture();
        let file = peer.join("add.py");
        let original = locate(&file, &deny).unwrap();
        let moved = temp.path().join("moved");
        fs::rename(&peer, &moved).unwrap();
        symlink(moved, &peer).unwrap();
        assert!(original.recheck(&file).is_err());
        assert!(open(&file, &deny, true).is_err());
    }
}

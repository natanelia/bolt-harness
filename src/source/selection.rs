//! Opt-in directory selection. This is a bounded, deterministic walk of
//! named source trees. No ignore files, build configs or hooks are evaluated.
use super::glob::Globs;
use super::listing::{Kind, Listing};
use super::*;

#[derive(clap::Args, Default, Clone, PartialEq, Eq)]
pub struct Approval {
    /// Approve a named source for inspection and private edits. Repeat as needed.
    #[arg(long = "file", visible_alias = "include", value_name = "PATH")]
    files: Vec<String>,
    /// Read-only input. This restriction also wins over a directory grant.
    #[arg(long = "read", value_name = "PATH")]
    read: Vec<String>,
    /// Approve a source directory recursively. Code files only. Tests stay read-only.
    #[arg(long = "scope", value_name = "DIR")]
    scopes: Vec<String>,
    /// Read-only code directory. Use . for the selected root.
    #[arg(long = "context", value_name = "DIR")]
    contexts: Vec<String>,
    /// Allow a new private file at this exact absent path. Its parent must exist.
    #[arg(long = "create", value_name = "PATH")]
    create: Vec<String>,
    /// Allow only private deletion at this exact existing source. No host writes.
    #[arg(long = "delete", value_name = "PATH")]
    delete: Vec<String>,
    /// Limit directory grants to matching basenames or project-relative paths. Repeat for a union.
    #[arg(long = "glob", value_name = "PATTERN")]
    pub(crate) globs: Vec<String>,
}
// An offline add-on is read-only. Its options must not offer editing grants.
#[derive(clap::Args)]
pub(crate) struct ReadSelection {
    /// Select a read-only input file. Repeat as needed.
    #[arg(long = "read", value_name = "PATH")]
    read: Vec<String>,
    /// Read code beneath a directory. Use . for the selected root.
    #[arg(long = "context", value_name = "DIR")]
    contexts: Vec<String>,
    /// Limit --context by basename or project-relative path. Repeat for a union.
    #[arg(long = "glob", value_name = "PATTERN")]
    globs: Vec<String>,
}

impl ReadSelection {
    pub(crate) fn into_approval(self) -> Result<Approval> {
        if !self.globs.is_empty() && self.contexts.is_empty() {
            return Err(Problem::blocked("Use --context DIR with --glob PATTERN."));
        }
        if self.read.is_empty() && self.contexts.is_empty() {
            return Err(Problem::blocked(
                "Select a file with --read PATH or a code directory with --context DIR.",
            ));
        }
        Ok(Approval {
            read: self.read,
            contexts: self.contexts,
            globs: self.globs,
            ..Approval::default()
        })
    }
}

impl Approval {
    pub fn summary(&self) -> Vec<(&'static str, &str)> {
        [
            ("edit", &self.files),
            ("read", &self.read),
            ("edit tree", &self.scopes),
            ("read tree", &self.contexts),
            ("create", &self.create),
            ("delete", &self.delete),
        ]
        .into_iter()
        .flat_map(|(kind, paths)| paths.iter().map(move |p| (kind, p.as_str())))
        .collect()
    }
    pub fn add(&mut self, kind: &str, path: &str) -> Result<()> {
        if kind == "glob" {
            if self.globs.iter().any(|g| g == path) {
                return Ok(());
            }
            let mut patterns = self.globs.clone();
            patterns.push(path.to_owned());
            Globs::new(&patterns)?;
            self.globs = patterns;
            return Ok(());
        }
        let directory = matches!(kind, "context" | "scope");
        if directory {
            directory_name(path)?;
        } else {
            valid_path(path)?;
            safe_text(path)?;
            if matches!(kind, "file" | "create" | "delete") && protected(path) {
                return Err(Problem::blocked(
                    "Tests and project controls require a read-only grant.",
                ));
            }
        }
        let same = match kind {
            "read" => &self.read,
            "file" => &self.files,
            "context" => &self.contexts,
            "scope" => &self.scopes,
            "create" => &self.create,
            "delete" => &self.delete,
            _ => return Err(Problem::blocked("Unknown grant.")),
        };
        if same.iter().any(|v| v == path) {
            return Ok(());
        }
        if directory {
            let covers = |root: &str, child: &str| {
                root == "."
                    || root == child
                    || child.strip_prefix(root).is_some_and(|s| s.starts_with('/'))
            };
            if self
                .scopes
                .iter()
                .chain(&self.contexts)
                .any(|other| covers(other, path) || covers(path, other))
            {
                return Err(Problem::blocked(
                    "Directory grants overlap. Use /clear before changing an existing tree grant.",
                ));
            }
            if self.scopes.len() + self.contexts.len() >= 16 {
                return Err(Problem::blocked(
                    "Choose at most 16 directories. Use /clear to start again.",
                ));
            }
        } else if self
            .read
            .iter()
            .chain(&self.files)
            .chain(&self.create)
            .chain(&self.delete)
            .any(|p| p == path)
        {
            return Err(Problem::blocked(
                "This path already has a different grant. Use /clear before changing it.",
            ));
        }
        if self.summary().len() >= 64 {
            return Err(Problem::blocked(
                "Choose at most 64 grants. Use /clear to start again.",
            ));
        }
        let paths = match kind {
            "read" => &mut self.read,
            "file" => &mut self.files,
            "context" => &mut self.contexts,
            "scope" => &mut self.scopes,
            "create" => &mut self.create,
            "delete" => &mut self.delete,
            _ => unreachable!(),
        };
        paths.push(path.to_owned());
        Ok(())
    }
    /// Replace a single tree with a subset of eligible members. Reject
    /// the complete batch before capture if any path falls outside the tree.
    pub(crate) fn narrow(&self, paths: &[&str], is_check: impl Fn(&str) -> bool) -> Result<Self> {
        let grants = self.summary();
        let [(kind @ ("read tree" | "edit tree"), root)] = grants.as_slice() else {
            return Err(Problem::blocked(
                "Use /pick with one /context or /scope directory.",
            ));
        };
        if !(1..=8).contains(&paths.len()) {
            return Err(Problem::blocked("Choose one to eight files."));
        }
        let globs = Globs::new(&self.globs)?;
        let mut selected = Self::default();
        for &path in paths {
            valid_path(path)?;
            safe_text(path)?;
            if !member(root, path) {
                return Err(Problem::blocked(
                    "Choose a code file inside the selected directory.",
                ));
            }
            if !globs.includes(path) {
                return Err(Problem::blocked(
                    "That path is outside the filtered selection.",
                ));
            }
            let edit = *kind == "edit tree" && !protected(path) && !is_check(path);
            selected.add(if edit { "file" } else { "read" }, path)?;
        }
        Ok(selected)
    }

    pub fn pin_test(&mut self, path: &str) -> Result<()> {
        if self
            .files
            .iter()
            .chain(self.create.iter())
            .chain(&self.delete)
            .any(|p| p.eq_ignore_ascii_case(path))
        {
            return Err(Problem::blocked(
                "The selected test file must stay read-only.",
            ));
        }
        if !self.read.iter().any(|p| p == path) {
            self.read.push(path.to_owned());
        }
        Ok(())
    }
    pub fn allows_deletion(&self) -> bool {
        !self.delete.is_empty()
    }
    pub(crate) fn no_paths(&self) -> bool {
        self.readonly() && self.read.is_empty() && self.contexts.is_empty()
    }
    pub fn readonly(&self) -> bool {
        self.files.is_empty()
            && self.scopes.is_empty()
            && self.create.is_empty()
            && self.delete.is_empty()
    }
    pub fn restrict(&mut self) {
        self.read.append(&mut self.files);
        self.read.append(&mut self.delete);
        self.contexts.append(&mut self.scopes);
        self.create.clear();
    }
}

#[derive(Default, Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Inventory {
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub(crate) project: bool,
    pub directories: Vec<(String, bool)>,
    pub omitted: usize,
    pub membership: String,
    #[serde(default, skip_serializing_if = "Globs::is_empty")]
    pub(crate) globs: Globs,
}

#[derive(Default)]
struct Walk<'a> {
    project: bool,
    // Each handle releases its scratch when recursion returns. Only a
    // 16 KiB buffer per active depth is needed on Linux (at most 16).
    buffers: Vec<Listing>,
    entries: usize,
    omitted: usize,
    paths: BTreeMap<String, bool>,
    // A guard has the pinned keys. Still visit every directory and check
    // every occurrence, but borrow the exact approved spelling on a hit.
    observed: BTreeMap<&'a str, bool>,
    dirs: BTreeMap<String, String>,
    directory_bytes: usize,
}

/// Apply the directory selector to a directly named member. The
/// subsequent checked open still validates its type and every ancestor.
pub(super) fn member(root: &str, path: &str) -> bool {
    let Some(relative) = (if root == "." {
        Some(path)
    } else {
        path.strip_prefix(root).and_then(|p| p.strip_prefix('/'))
    }) else {
        return false;
    };
    !relative.split('/').any(omitted) && code(relative)
}

pub(super) fn omitted(name: &str) -> bool {
    name.starts_with('.')
        || [
            "node_modules",
            "vendor",
            "__pycache__",
            "target",
            "secrets",
            "credentials",
            "venv",
        ]
        .iter()
        .any(|reserved| name.eq_ignore_ascii_case(reserved))
}

pub(super) fn code(path: &str) -> bool {
    matches!(
        path.rsplit_once('.').map(|v| v.1),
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
                | "rs"
                | "go"
                | "java"
                | "swift"
                | "cpp"
                | "c"
                | "h"
        )
    )
}

/// These text inputs are eligible only by name. This does not opt
/// unknown lock files, executable controls or binary locks into a walk.
fn named_control(name: &str) -> Option<&'static str> {
    match name {
        "package.json"
        | "pyproject.toml"
        | "cargo.toml"
        | "cargo.lock"
        | "package-lock.json"
        | "pnpm-lock.yaml"
        | "yarn.lock"
        | "poetry.lock"
        | "uv.lock"
        | "pipfile"
        | "pipfile.lock"
        | "bun.lock"
        | "npm-shrinkwrap.json" => Some("dependency_manifest"),
        "setup.py" | "setup.cfg" | "build.rs" | "tsconfig.json" | "jsconfig.json" | "deno.json"
        | "pytest.ini" | "tox.ini" | "makefile" => Some("project_control"),
        _ => None,
    }
}

pub(super) fn explicit_control(path: &str) -> bool {
    let name = path
        .rsplit('/')
        .next()
        .unwrap_or_default()
        .to_ascii_lowercase();
    named_control(&name).is_some()
}

/// The publication summary and edit admission must agree on path hints.
/// A source path outside this list has no claim of being hand-authored.
pub(crate) fn protected_role(path: &str) -> Option<&'static str> {
    path.to_ascii_lowercase().split('/').find_map(|name| {
        if matches!(
            name,
            "tests" | "test" | "__tests__" | "fixtures" | "spec" | "__snapshots__" | "conftest.py"
        ) || name.contains(".test.")
            || name.contains(".spec.")
            || name.starts_with("test_")
            || name.contains("_test.")
        {
            Some("test_or_fixture")
        } else if name == "generated" || name.contains(".generated.") {
            Some("generated_hint")
        } else if name.starts_with("requirements") && name.ends_with(".txt") {
            Some("dependency_manifest")
        } else if name.contains(".config.")
            || name.starts_with("tsconfig.") && name.ends_with(".json")
        {
            Some("project_control")
        } else {
            named_control(name)
        }
    })
}

fn protected(path: &str) -> bool {
    protected_role(path).is_some()
}

fn directory_name(path: &str) -> Result<()> {
    if path != "." {
        // Validate the directory components plus room for a source name.
        // A directory is not itself required to end in a source extension.
        valid_path(&format!("{path}/file.py"))?;
        safe_text(path)?;
    }
    Ok(())
}

pub(super) fn select_dir(root: &Dir, path: &str) -> Result<Dir> {
    directory_name(path)?;
    let mut selected = root
        .try_clone()
        .map_err(|e| Problem::io("Cannot open source root", e))?;
    if path != "." {
        for part in path.split('/') {
            selected = below(&selected, part)?;
        }
    }
    Ok(selected)
}

impl<'a> Walk<'a> {
    fn visit(
        &mut self,
        dir: &Dir,
        prefix: &str,
        allow: bool,
        globs: &Globs,
        approved: Option<&'a Original>,
    ) -> Result<()> {
        let id = identity(
            &dir.dir_metadata()
                .map_err(|e| Problem::io("Cannot identify the source directory", e))?,
        );
        // Bound the directory inventory independently of the included
        // source bytes. A filter never enlarges the private file budget.
        self.directory_bytes += prefix.len() + id.len() + 128;
        if self.directory_bytes > 512 * 1024 {
            return Err(Problem::exhausted(
                "Directory identity records exceed 512 KiB.",
            ));
        }
        if self.dirs.insert(prefix.to_owned(), id).is_some() {
            return Err(Problem::blocked(
                "Directory grants overlap. Select disjoint directories and use --read for individual exceptions.",
            ));
        }
        let (folders, entries) = if globs.is_empty() && !self.project {
            (128, 2048)
        } else {
            (2048, 65536)
        };
        if self.dirs.len() > folders {
            return Err(Problem::exhausted(format!(
                "Directory selection exceeds {folders} folders. Narrow the scope.",
            )));
        }
        let filter = globs.directory(prefix);
        let mut listing = self.buffers.pop().unwrap_or_default();
        listing.read(dir, |name, kind| {
            self.entries += 1;
            if self.entries > entries {
                return Err(Problem::exhausted(format!(
                    "Directory selection exceeds {entries} entries. Narrow the scope.",
                )));
            }
            if kind == Kind::Omitted || kind == Kind::File && (!code(name) || !filter.includes(name)) {
                self.omitted += 1;
                return Ok(());
            }
            let path = if prefix == "." {
                std::borrow::Cow::Borrowed(name)
            } else {
                std::borrow::Cow::Owned(format!("{prefix}/{name}"))
            };
            if kind == Kind::Directory {
                valid_path(&format!("{path}/file.py"))?;
                self.visit(&below(dir, name)?, &path, allow, globs, approved)?;
            } else {
                // Only the identical name from this live seal can reuse its
                // path and disclosure checks. Still enumerate the whole tree,
                // check entry types, and reconstruct the membership digest.
                let duplicate = if let Some(original) = approved {
                    let (name, _) = original.get_key_value(path.as_ref()).ok_or_else(stale_source)?;
                    self.observed.insert(name.as_str(), allow && !protected(name))
                } else {
                    valid_path(&path)?;
                    safe_text(&path)?;
                    let writable = allow && !protected(&path);
                    self.paths.insert(path.into_owned(), writable)
                };
                if duplicate.is_some() {
                    return Err(Problem::blocked("Duplicate directory entry."));
                }
                if !self.project && self.paths.len() + self.observed.len() > PATH_CAP {
                    return Err(Problem::exhausted(
                        "Directory selection exceeds 64 source files. Narrow the scope or add --glob.",
                    ));
                }
            }
            Ok(())
        })?;
        self.buffers.push(listing);
        Ok(())
    }
}
impl Inventory {
    fn walk<'a>(&self, dir: &Dir, approved: Option<&'a Original>) -> Result<(Walk<'a>, String)> {
        let mut walk = Walk {
            project: self.project,
            ..Default::default()
        };
        for (path, allow) in &self.directories {
            walk.visit(&select_dir(dir, path)?, path, *allow, &self.globs, approved)?;
        }
        let id = if approved.is_some() {
            tree_hash(
                "bolt.inventory/1",
                &(&walk.dirs, &walk.observed, walk.omitted),
                walk.observed.len(),
            )
        } else {
            tree_hash(
                "bolt.inventory/1",
                &(&walk.dirs, &walk.paths, walk.omitted),
                walk.paths.len(),
            )
        };
        Ok((walk, id))
    }
    /// Reconstruct the original inventory from only the approved file
    /// operations. Bind all unrelated paths and directory identities.
    pub(super) fn postimage(
        &self,
        dir: &Dir,
        created: &BTreeSet<&str>,
        deleted: &BTreeSet<&str>,
    ) -> bool {
        let Ok((mut walk, _)) = self.walk(dir, None) else {
            return false;
        };
        for path in created {
            let parent = path.rsplit_once('/').map_or(".", |p| p.0);
            if !walk.dirs.contains_key(parent) {
                continue;
            }
            if code(path) && self.globs.includes(path) {
                if walk.paths.remove(*path).is_none() {
                    return false;
                }
            } else if let Some(n) = walk.omitted.checked_sub(1) {
                walk.omitted = n;
            } else {
                return false;
            }
        }
        for path in deleted {
            let parent = path.rsplit_once('/').map_or(".", |p| p.0);
            if !walk.dirs.contains_key(parent) {
                continue;
            }
            if code(path) && self.globs.includes(path) {
                // Deletion is never granted on a read-only tree or a protected path.
                if walk.paths.insert((*path).to_owned(), true).is_some() {
                    return false;
                }
            } else {
                walk.omitted += 1;
            }
        }
        tree_hash(
            "bolt.inventory/1",
            &(&walk.dirs, &walk.paths, walk.omitted),
            walk.paths.len(),
        ) == self.membership
    }
    pub(super) fn current(&self, dir: &Dir, approved: Option<&Original>) -> bool {
        self.walk(dir, approved)
            .is_ok_and(|(_, id)| id == self.membership)
    }
}

pub(super) struct Selected {
    pub paths: BTreeMap<String, bool>,
    pub new_files: BTreeSet<String>,
    pub deletions: BTreeSet<String>,
    pub inventory: Inventory,
}

impl Approval {
    pub(super) fn select(&self, dir: &Dir, project: bool) -> Result<Selected> {
        if self.scopes.len() + self.contexts.len() > 16
            || self.files.len() + self.read.len() + self.create.len() + self.delete.len() > PATH_CAP
        {
            return Err(Problem::exhausted(
                "Select up to 16 disjoint directories and 64 total files.",
            ));
        }
        if !self.globs.is_empty() && self.scopes.is_empty() && self.contexts.is_empty() {
            return Err(Problem::blocked("--glob requires --context or --scope."));
        }
        let mut inventory = Inventory {
            project,
            globs: Globs::new(&self.globs)?,
            directories: self
                .scopes
                .iter()
                .map(|p| (p.clone(), true))
                .chain(self.contexts.iter().map(|p| (p.clone(), false)))
                .collect(),
            ..Default::default()
        };
        inventory.directories.sort();
        let (walk, membership) = inventory.walk(dir, None)?;
        inventory.membership = membership;
        inventory.omitted = walk.omitted;
        let mut paths = walk.paths;
        let mut new_files = BTreeSet::new();
        let mut explicit = BTreeSet::new();
        for (p, writable, new) in self
            .files
            .iter()
            .map(|p| (p, true, false))
            .chain(self.read.iter().map(|p| (p, false, false)))
            .chain(self.create.iter().map(|p| (p, true, true)))
            .chain(self.delete.iter().map(|p| (p, true, false)))
        {
            valid_path(p)?;
            safe_text(p)?;
            if !explicit.insert(p) {
                return Err(Problem::blocked("Duplicate explicit path grant."));
            }
            if writable && protected(p) {
                return Err(Problem::blocked(
                    "Tests and project controls require a read-only grant.",
                ));
            }
            if new {
                if paths.contains_key(p) {
                    return Err(Problem::blocked("--create requires an absent path."));
                }
                new_files.insert(p.clone());
            }
            // Filtering an existing read tree cannot upgrade an explicit
            // path that was read-only before the selection narrowed.
            let writable = writable
                && (new
                    || inventory.globs.is_empty()
                    || !code(p)
                    || !self.contexts.iter().any(|root| {
                        root == "."
                            || p.strip_prefix(root)
                                .is_some_and(|rest| rest.starts_with('/'))
                    }));
            paths
                .entry(p.clone())
                .and_modify(|allow| *allow &= writable)
                .or_insert(writable);
        }
        for path in &self.delete {
            if paths.get(path) != Some(&true)
                || self.contexts.iter().any(|root| {
                    root == "."
                        || path
                            .strip_prefix(root)
                            .is_some_and(|rest| rest.starts_with('/'))
                })
            {
                return Err(Problem::blocked(
                    "A read-only tree cannot authorize deletion.",
                ));
            }
        }
        // An authenticated live chat seals the root identity only.
        if paths.is_empty() && !(project && self.no_paths()) {
            return Err(Problem::blocked(
                if self.readonly() && !self.contexts.is_empty() {
                    "No source files selected. Check --context DIR and its filters or use --read PATH."
                } else {
                    "No source files selected. Use --scope, --file, --context or --read."
                },
            ));
        }
        if !project && paths.len() > PATH_CAP {
            return Err(Problem::exhausted("A task can include up to 64 files."));
        }
        Ok(Selected {
            paths,
            new_files,
            deletions: self.delete.iter().cloned().collect(),
            inventory,
        })
    }
}

/// Bind either side of a create/delete operation to the exact parent.
pub(super) fn slot(dir: &Dir, path: &str) -> Result<String> {
    valid_path(path)?;
    let folder = path.rsplit_once('/').map_or(".", |v| v.0);
    let parent = select_dir(dir, folder)?;
    let parent_id = identity(&parent.dir_metadata().map_err(|_| stale_source())?);
    Ok(hash_json("bolt.absent/1", &(&parent_id, path)))
}

/// Observe a single exact name, rejecting aliases and a substituted parent.
pub(super) fn observe_slot(dir: &Dir, path: &str, expected: &str) -> Result<FileView> {
    valid_path(path)?;
    let (folder, leaf) = path.rsplit_once('/').unwrap_or((".", path));
    let parent = select_dir(dir, folder)?;
    let parent_id = identity(&parent.dir_metadata().map_err(|_| stale_source())?);
    if hash_json("bolt.absent/1", &(&parent_id, path)) != expected {
        return Err(stale_source());
    }
    match parent.symlink_metadata(leaf) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            let view = absent(dir, path)?;
            return if view.id.encoded() == expected.as_bytes() {
                Ok(view)
            } else {
                Err(stale_source())
            };
        }
        Ok(meta) if ordinary(&meta) => (),
        _ => return Err(stale_source()),
    }
    let mut seen = false;
    for (i, entry) in parent.entries().map_err(|_| stale_source())?.enumerate() {
        if i >= 2048 {
            return Err(stale_source());
        }
        let name = entry.map_err(|_| stale_source())?.file_name();
        if name.to_string_lossy().eq_ignore_ascii_case(leaf) {
            if seen || name != leaf {
                return Err(stale_source());
            }
            seen = true;
        }
    }
    if !seen {
        return Err(stale_source());
    }
    let view = read_selected(dir, path)?;
    let check = select_dir(dir, folder)?;
    if identity(&check.dir_metadata().map_err(|_| stale_source())?) != parent_id {
        return Err(stale_source());
    }
    Ok(view)
}

/// Bind a requested new file to its parent identity and absence. Empty text is
/// an editing placeholder only and is excluded from the baseline VM.
pub(super) fn absent(dir: &Dir, path: &str) -> Result<FileView> {
    valid_path(path)?;
    let (d, name) = path.rsplit_once('/').unwrap_or((".", path));
    let parent = select_dir(dir, d)?;
    if !matches!(parent.symlink_metadata(name), Err(e) if e.kind()==std::io::ErrorKind::NotFound) {
        return Err(Problem::blocked(
            "--create requires an absent file with an existing parent.",
        ));
    }
    let mut found = 0;
    for entry in parent
        .entries()
        .map_err(|e| Problem::io("Cannot establish file absence", e))?
    {
        found += 1;
        if found > 2048 {
            return Err(Problem::exhausted(
                "Cannot establish absence in a directory of more than 2048 entries.",
            ));
        }
        if entry
            .map_err(|e| Problem::io("Cannot check file absence", e))?
            .file_name()
            .to_string_lossy()
            .eq_ignore_ascii_case(name)
        {
            return Err(Problem::blocked(
                "A case alias exists for the requested new file.",
            ));
        }
    }
    let parent_id = identity(
        &parent
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot identify the new file's parent", e))?,
    );
    let id = hash_json("bolt.absent/1", &(&parent_id, path));
    let manifest = Manifest::absent(path);
    Ok(FileView {
        manifest,
        id: FileHash::from_digest(&id),
        source: String::new(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selected_members_keep_only_rights_the_tree_would_supply() {
        for op in ["scope", "context"] {
            let mut grant = Approval::default();
            grant.add(op, "src").unwrap();
            grant.add("glob", "*.ts").unwrap();
            for invalid in [
                "extra.ts",
                "src2/a.ts",
                "src/../a.ts",
                "src/lib/data.json",
                "src/lib/other.py",
                "src/.build/x.ts",
                "src/Vendor/a.ts",
                "src/venv/a.ts",
            ] {
                assert!(
                    grant.narrow(&["src/main.ts", invalid], |_| false).is_err(),
                    "{invalid}"
                );
            }
            for (path, check) in [
                ("src/main.ts", false),
                ("src/main.ts", true),
                ("src/tests/a.ts", false),
                ("src/main.test.ts", false),
            ] {
                let picked = grant.narrow(&[path], |_| check).unwrap();
                let mode = if op == "scope" && !check && path == "src/main.ts" {
                    "edit"
                } else {
                    "read"
                };
                assert_eq!(picked.summary(), [(mode, path)]);
                assert!(picked.globs.is_empty());
                assert!(!picked.allows_deletion());
            }
            let paths = ["src/main.ts", "src/tests/ok.ts", "src/demo.ts", "src/a.ts"];
            let picked = grant.narrow(&paths, |p| p == "src/demo.ts").unwrap();
            let edit = if op == "scope" { "edit" } else { "read" };
            for (path, right) in paths.iter().zip([edit, "read", "read", edit]) {
                assert!(picked.summary().contains(&(right, *path)));
            }
            assert_eq!(picked.summary().len(), 4);
            assert!(grant.narrow(&[], |_| false).is_err());
            assert!(grant.narrow(&["src/z.ts"; 9], |_| false).is_err());
            grant.add("read", "extra.ts").unwrap();
            assert!(grant.narrow(&["src/main.ts"], |_| false).is_err());
        }
    }

    #[test]
    fn private_walk_reuses_scratch_across_siblings_and_observes_late_members() {
        let temp = tempfile::tempdir().unwrap();
        for slot in 0..6 {
            let path = temp.path().join(format!("d{slot}/src/inner"));
            std::fs::create_dir_all(&path).unwrap();
            std::fs::write(path.join("focus.ts"), "export const item = 1;").unwrap();
            std::fs::write(path.join("omitted.ts"), [0xff]).unwrap();
            std::fs::write(path.join(".private"), [0xff]).unwrap();
        }
        let dir = root(temp.path()).unwrap().1;
        let inventory = Inventory {
            directories: vec![(".".into(), true)],
            globs: Globs::new(&["d?/**/focus*.ts".into()]).unwrap(),
            ..Default::default()
        };
        let (first, seal) = inventory.walk(&dir, None).unwrap();
        assert_eq!(first.entries, 36);
        assert_eq!(first.dirs.len(), 19);
        assert_eq!(first.paths.len(), 6);
        assert_eq!(first.omitted, 12);
        assert_eq!(first.buffers.len(), 4);
        assert_eq!(inventory.walk(&dir, None).unwrap().1, seal);
        std::fs::write(temp.path().join("d5/src/inner/focusExtra.ts"), []).unwrap();
        let (last, changed) = inventory.walk(&dir, None).unwrap();
        assert_eq!(last.paths.len(), 7);
        assert_ne!(seal, changed);
        assert_eq!(last.buffers.len(), 4);
    }

    #[test]
    fn directory_grants_match_path_checks_and_reject_conflicts_before_mutation() {
        let mut a = Approval::default();
        for name in [
            "",
            "..",
            "/tmp",
            "src/../test",
            "src/",
            "node_modules",
            ".git",
            "private/secrets",
        ] {
            assert!(a.add("context", name).is_err(), "{name}");
        }
        for name in ["src", "lib/sub folder", "src2"] {
            a.add("context", name).unwrap();
            a.add("context", name).unwrap();
        }
        for name in [".", "src", "src/sub", "lib"] {
            assert!(a.add("scope", name).is_err(), "{name}");
        }
        assert_eq!(a.summary().len(), 3);
        assert!(a.readonly());
        a.add("scope", "project").unwrap();
        a.add("read", "project/pricing.py").unwrap();
        assert!(a.add("file", "project/pricing.py").is_err());
        assert!(a.add("create", "project/pricing.py").is_err());
        assert!(a.add("file", "project/store.test.ts").is_err());
        assert_eq!(a.summary().len(), 5);
    }

    #[test]
    fn reserved_spellings_stay_excluded_before_name_matching() {
        for source in [
            "node_modules",
            "vendor",
            "__pycache__",
            "target",
            "secrets",
            "credentials",
            "venv",
        ] {
            let mut variant = source.as_bytes().to_vec();
            for byte in 0..variant.len() {
                variant[byte].make_ascii_uppercase();
                let mixed = std::str::from_utf8(&variant).unwrap();
                assert!(omitted(mixed));
                assert!(!omitted(&format!("{mixed}.ts")));
            }
        }
        assert!(omitted(".hidden.py"));
        assert!(!omitted("model.py"));
    }

    #[test]
    fn directory_and_file_limits_do_not_prevent_reselecting_an_exact_path() {
        let mut a = Approval::default();
        for n in 0..16 {
            a.add("context", &format!("dir{n}")).unwrap();
        }
        assert!(a.add("scope", "another").is_err());
        for n in 0..48 {
            a.add("file", &format!("file{n}.ts")).unwrap();
        }
        a.add("file", "file0.ts").unwrap();
        a.add("context", "dir0").unwrap();
        assert!(a.add("read", "another.py").is_err());
        assert_eq!(a.summary().len(), 64);
    }

    #[test]
    fn compact_manifest_preserves_canonical_json_and_rejects_invalid_digests() {
        let path = "src/item.py";
        let body = "n = 1\n";
        let content = digest("bolt.file/1", &[body.as_bytes()]);
        let revision = digest(
            "bolt.working/1",
            &[
                path.as_bytes(),
                b"file",
                &0o644_u32.to_be_bytes(),
                content.as_bytes(),
            ],
        );
        let old = format!(
            r#"{{"present":true,"path":"{path}","bytes":6,"mode":420,"content":"{content}","revision":"{revision}"}}"#
        );
        let m = Manifest::new(path, 0o644, body);
        assert_eq!(serde_json::to_string(&m).unwrap(), old);
        assert_eq!(serde_json::from_str::<Manifest>(&old).unwrap(), m);
        for invalid in [
            String::new(),
            content.to_uppercase(),
            "g".repeat(64),
            "0".repeat(63),
        ] {
            assert!(serde_json::from_str::<Manifest>(&old.replace(&content, &invalid)).is_err());
        }
        let absent = Manifest::absent(path);
        assert_eq!(
            absent.revision,
            digest("bolt.absence/1", &[path.as_bytes()])
        );
    }

    #[test]
    fn folded_aliases_cover_uppercase_collisions_without_a_lowercase_name() {
        for pair in [
            ["src/foo.py", "src/Foo.py"],
            ["src/Foo.py", "SRC/foo.py"],
            ["Src/Foo.py", "sRC/fOo.py"],
        ] {
            let paths = pair.map(|key| (key.to_owned(), true)).into_iter().collect();
            assert!(unique_spellings(&paths).is_err());
        }
        let paths = ["src/Foo.py", "Src/bar.py", "src/item.py"]
            .map(|key| (key.to_owned(), true))
            .into_iter()
            .collect();
        unique_spellings(&paths).unwrap();
    }

    #[test]
    fn borrowed_walk_and_sealed_nodes_match_the_inline_digests_and_recheck_changes() {
        let temp = tempfile::tempdir().unwrap();
        let (project, dir) = root(temp.path()).unwrap();
        let id = directory_id(&dir).unwrap();
        for i in 0..514 {
            fs::write(project.join(format!("widget.{i}.py")), "a = 1\n").unwrap();
        }
        let mut grant = Approval::default();
        grant.add("scope", ".").unwrap();
        grant.add("read", "widget.1.py").unwrap();
        grant.add("create", "later.py").unwrap();
        grant.add("delete", "widget.2.py").unwrap();
        let (scope, original) = Scope::seal_at(&project, &grant, Some((&project, &id))).unwrap();
        let inv = &scope.inventory;
        let (walk, _) = inv.walk(&dir, None).unwrap();
        let old = hash_json("bolt.inventory/1", &(&walk.dirs, &walk.paths, walk.omitted));
        assert_eq!(inv.membership, old);
        let (guard, replay) = inv.walk(&dir, Some(&original)).unwrap();
        assert_eq!(replay, old);
        assert_eq!(guard.observed.len(), walk.paths.len());
        assert!(guard.paths.is_empty());
        let nodes: Vec<_> = scope
            .entries
            .values()
            .map(|e| (&e.manifest, e.writable))
            .collect();
        let removed = [scope.entries["widget.2.py"].manifest.revision];
        assert_eq!(
            scope.revision,
            hash_json("bolt.project/2", &(nodes, removed))
        );
        assert_eq!(scope.version(&original).unwrap(), scope.revision);
        let mut changed = original.files.clone();
        changed.insert("widget.0.py".into(), "a = 2\n".into());
        assert_eq!(
            scope.version(&changed).unwrap(),
            scope.private_id(&changed, &original).unwrap()
        );
        changed.insert("widget.1.py".into(), "a = 2\n".into());
        assert!(scope.private_id(&changed, &original).is_err());
        fs::write(project.join("widget.513.py"), "a = 2\n").unwrap();
        assert!(scope.guard(&original).is_err());
        fs::write(project.join("widget.513.py"), "a = 1\n").unwrap();
        scope.guard(&original).unwrap();
        fs::write(project.join("other.py"), "a = 1\n").unwrap();
        assert!(scope.guard(&original).is_err());
    }
}

//! Optional, session-local Git HEAD label. No project or Git discovery.
//! Only select on an explicit operator choice naming this exact metadata file.
use crate::{policy::Right, runtime::Clock, source};
use cap_fs_ext::{DirExt, MetadataExt};
use cap_std::fs::{Dir, Metadata};
use std::path::{Path, PathBuf};

const LIMIT: usize = 128;

#[derive(Default)]
pub(super) struct Branch(Option<Choice>);

// Keep both directories pinned so their inode numbers cannot be reused.
// A replacement HEAD file is normal. A replacement repository needs a new choice.
struct Choice {
    path: PathBuf,
    root: Dir,
    git: Dir,
    policy: Option<String>,
}

fn directory(m: &Metadata) -> bool {
    #[cfg(windows)]
    if cap_std::fs::MetadataExt::file_attributes(m) & 0x400 != 0 {
        return false;
    }
    m.is_dir() && !m.is_symlink()
}

fn identity(dir: &Dir) -> Option<(u64, u64)> {
    let m = dir.dir_metadata().ok()?;
    (directory(&m) && m.ino() != 0).then(|| (m.dev(), m.ino()))
}

fn project(base: &Path, clock: &Clock) -> Option<(PathBuf, Dir)> {
    if clock.limits.bare {
        return None;
    }
    clock.guard().ok()?;
    clock.limits.permit(Some(base), &[Right::Read]).ok()?;
    let (path, root) = source::root(base).ok()?;
    clock.limits.permit(Some(&path), &[Right::Read]).ok()?;
    clock.guard().ok()?;
    Some((path, root))
}

fn metadata(root: &Dir) -> Option<Dir> {
    // A linked worktree's .git is a file. Never read it or follow its pointer.
    if !directory(&root.symlink_metadata(".git").ok()?) {
        return None;
    }
    let git = root.open_dir_nofollow(".git").ok()?;
    (identity(root)?.0 == identity(&git)?.0).then_some(git)
}

impl Choice {
    fn current(&self, base: &Path, clock: &Clock) -> Option<Dir> {
        if self.policy != clock.limits.policy_id {
            return None;
        }
        let (path, root) = project(base, clock)?;
        if self.path != path || identity(&self.root)? != identity(&root)? {
            return None;
        }
        let git = metadata(&root)?;
        if identity(&self.git)? != identity(&git)? {
            return None;
        }
        clock.guard().ok()?;
        Some(git)
    }
}

impl Branch {
    pub(super) fn clear(&mut self) {
        self.0 = None;
    }

    pub(super) fn select(&mut self, base: &Path, clock: &Clock) {
        self.clear();
        if let Some((path, root)) = project(base, clock)
            && let Some(git) = metadata(&root)
        {
            self.0 = Some(Choice {
                path,
                root,
                git,
                policy: clock.limits.policy_id.clone(),
            });
        }
    }

    // Sample once at the next prompt boundary. No stale value on a failed read.
    pub(super) fn label(&mut self, base: &Path, clock: &Clock) -> Option<String> {
        let choice = self.0.take()?;
        let git = choice.current(base, clock)?;
        let name = source::read_checked(&git, "HEAD", LIMIT)
            .ok()
            .and_then(|bytes| parse(&bytes).map(str::to_owned));
        choice.current(base, clock)?;
        self.0 = Some(choice);
        name
    }
}

// Accept a conservative display subset of local names. Never resolve the ref.
fn parse(bytes: &[u8]) -> Option<&str> {
    let name = std::str::from_utf8(bytes)
        .ok()?
        .strip_prefix("ref: refs/heads/")?
        .strip_suffix('\n')?;
    if name.len() > 80
        || name == "HEAD"
        || name.starts_with('-')
        || name.contains("..")
        || name.split('/').any(|part| {
            part.is_empty()
                || part.starts_with('.')
                || part.ends_with('.')
                || part.ends_with(".lock")
                || !part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
        })
    {
        return None;
    }
    source::safe_text(name).ok()?;
    Some(name)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::{
        fs,
        sync::{Arc, atomic::AtomicBool},
    };

    fn clock() -> Clock {
        Clock::new(Limits::new(60, 128), Arc::new(AtomicBool::new(false)))
    }

    fn repository() -> tempfile::TempDir {
        let root = tempfile::tempdir().unwrap();
        let git = root.path().join(".git");
        fs::create_dir(&git).unwrap();
        fs::write(git.join("HEAD"), "ref: refs/heads/main\n").unwrap();
        root
    }

    #[test]
    fn only_screened_local_ref_names_are_labels() {
        assert_eq!(parse(b"ref: refs/heads/fix/a_2.0-b\n"), Some("fix/a_2.0-b"));
        for s in [
            "",
            "HEAD",
            "-x",
            "a/.hidden",
            "a//b",
            "a/b.lock",
            "a..b",
            "main\nsecond",
            "a\rb",
            "main\x1b[2J",
            "x\u{202e}y",
            "branch status",
            "feature/GHP_fixture",
        ] {
            assert!(parse(format!("ref: refs/heads/{s}\n").as_bytes()).is_none());
        }
        for bytes in [
            b"ref: refs/tags/v1\n".as_slice(),
            b"ref: refs/remotes/origin/main\n",
            b"0000000000000000000000000000000000000000\n",
            b"ref: refs/heads/\xff\n",
        ] {
            assert!(parse(bytes).is_none());
        }
    }

    #[test]
    fn explicit_choice_only_and_no_previous_value_after_drift() {
        let repo = repository();
        let d = repo.path();
        let mut branch = Branch::default();
        let mut clock = clock();
        assert!(branch.label(d, &clock).is_none());
        clock.limits.bare = true;
        branch.select(d, &clock);
        clock.limits.bare = false;
        assert!(branch.label(d, &clock).is_none());
        branch.select(d, &clock);
        assert_eq!(branch.label(d, &clock).as_deref(), Some("main"));
        fs::write(d.join(".git/HEAD"), vec![b'a'; LIMIT + 1]).unwrap();
        assert!(branch.label(d, &clock).is_none());
        fs::write(d.join(".git/HEAD"), "ref: refs/heads/next\n").unwrap();
        assert_eq!(branch.label(d, &clock).as_deref(), Some("next"));
        clock.limits.policy_id = Some("a".repeat(64));
        assert!(branch.label(d, &clock).is_none());
        clock.limits.policy_id = None;
        assert!(branch.label(d, &clock).is_none());
        branch.select(d, &clock);
        branch.clear();
        assert!(branch.label(d, &clock).is_none());
    }

    #[cfg(unix)]
    #[test]
    fn no_links_pointer_files_or_repository_swaps() {
        use std::os::unix::fs::symlink;
        let outer = repository();
        let d = outer.path();
        let git = d.join(".git");
        let spare = d.join("spare");
        let mut branch = Branch::default();
        let clock = clock();
        branch.select(d, &clock);
        fs::rename(&git, &spare).unwrap();
        fs::create_dir(&git).unwrap();
        fs::write(git.join("HEAD"), "ref: refs/heads/other\n").unwrap();
        assert!(branch.label(d, &clock).is_none());
        fs::remove_file(git.join("HEAD")).unwrap();
        fs::hard_link(spare.join("HEAD"), git.join("HEAD")).unwrap();
        branch.select(d, &clock);
        assert!(branch.label(d, &clock).is_none());
        fs::remove_file(git.join("HEAD")).unwrap();
        symlink(spare.join("HEAD"), git.join("HEAD")).unwrap();
        assert!(branch.label(d, &clock).is_none());
        branch.clear();
        fs::remove_file(git.join("HEAD")).unwrap();
        fs::remove_dir(&git).unwrap();
        symlink(&spare, &git).unwrap();
        branch.select(d, &clock);
        assert!(branch.label(d, &clock).is_none());
        fs::remove_file(&git).unwrap();
        fs::write(&git, "gitdir: spare\n").unwrap();
        branch.select(d, &clock);
        assert!(branch.label(d, &clock).is_none());
    }
}

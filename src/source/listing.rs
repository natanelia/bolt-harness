//! Borrow names until selection. A live scan finishes each listing before
//! descending. A private seal reuses one reader per active directory depth.
use super::{Dir, Problem, Result, selection};

#[derive(Debug, PartialEq, Eq)]
pub(super) enum Kind {
    Omitted,
    Directory,
    File,
}

fn classify(directory: bool, regular: bool) -> Result<Kind> {
    match (directory, regular) {
        (true, false) => Ok(Kind::Directory),
        (false, true) => Ok(Kind::File),
        _ => Err(Problem::blocked(
            "Directory contains links or special files. Choose one regular file.",
        )),
    }
}

#[derive(Default)]
pub(super) struct Listing {
    #[cfg(target_os = "linux")]
    scratch: Vec<u8>,
}

impl Listing {
    #[cfg(target_os = "linux")]
    pub fn read(
        &mut self,
        dir: &Dir,
        mut visit: impl FnMut(&str, Kind) -> Result<()>,
    ) -> Result<()> {
        use rustix::fs::{Mode, OFlags, RawDir, openat};
        // A new description starts at offset zero even when the input is an
        // O_PATH handle. "." is fixed and resolved on the approved handle.
        let fd = openat(
            dir,
            ".",
            OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty(),
        )
        .map_err(|e| Problem::io("Cannot list sources", e.into()))?;
        self.scratch.reserve_exact(16 * 1024);
        let mut listing = RawDir::new(fd, self.scratch.spare_capacity_mut());
        while let Some(entry) = listing.next() {
            let entry = entry.map_err(|e| Problem::io("Cannot inspect source entry", e.into()))?;
            let name = entry
                .file_name()
                .to_str()
                .map_err(|_| Problem::blocked("Invalid source name."))?;
            if !matches!(name, "." | "..") {
                visit(name, linux_kind(dir, name, entry.file_type())?)?;
            }
        }
        Ok(())
    }

    #[cfg(not(target_os = "linux"))]
    pub fn read(&mut self, dir: &Dir, visit: impl FnMut(&str, Kind) -> Result<()>) -> Result<()> {
        portable(dir, visit)
    }
}

// The directory entry is only a routing hint. Opening a selected file
// still requires the same no-follow, identity, link and mode checks.
#[cfg(target_os = "linux")]
fn linux_kind(dir: &Dir, name: &str, hint: rustix::fs::FileType) -> Result<Kind> {
    use rustix::fs::FileType;
    if selection::omitted(name) {
        return Ok(Kind::Omitted);
    }
    if hint == FileType::Unknown {
        let meta = dir
            .symlink_metadata(name)
            .map_err(|e| Problem::io("Cannot inspect source type", e))?;
        return classify(meta.is_dir(), meta.is_file());
    }
    classify(hint == FileType::Directory, hint == FileType::RegularFile)
}

#[cfg(any(test, not(target_os = "linux")))]
fn portable(dir: &Dir, mut visit: impl FnMut(&str, Kind) -> Result<()>) -> Result<()> {
    for item in dir
        .entries()
        .map_err(|e| Problem::io("Cannot list sources", e))?
    {
        let item = item.map_err(|e| Problem::io("Cannot inspect source entry", e))?;
        let name = item
            .file_name()
            .into_string()
            .map_err(|_| Problem::blocked("Invalid source name."))?;
        let kind = if selection::omitted(&name) {
            Kind::Omitted
        } else {
            let ty = item
                .file_type()
                .map_err(|e| Problem::io("Cannot inspect source type", e))?;
            classify(
                !ty.is_symlink() && ty.is_dir(),
                !ty.is_symlink() && ty.is_file(),
            )?
        };
        visit(&name, kind)?;
    }
    Ok(())
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    use rustix::fs::FileType::Unknown;
    use std::{fs, os::unix::fs::symlink};

    #[test]
    fn repeated_batches_agree_with_portable_entries_and_type_fallback() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path();
        for n in 0..620 {
            fs::write(
                path.join(format!("type_{n:06}_{}.ts", "x".repeat(n % 200))),
                b"",
            )
            .unwrap();
        }
        fs::create_dir(path.join("src")).unwrap();
        fs::write(path.join("visible.py"), b"").unwrap();
        symlink("src", path.join(".hidden")).unwrap();
        let dir = crate::source::root(path).unwrap().1;
        let mut reference = vec![];
        portable(&dir, |name, kind| {
            reference.push((name.to_owned(), kind));
            Ok(())
        })
        .unwrap();
        reference.sort_by(|a, b| a.0.cmp(&b.0));
        assert_eq!(reference.len(), 623);
        let mut reader = Listing::default();
        for _ in 0..2 {
            let mut actual = vec![];
            reader
                .read(&dir, |name, kind| {
                    assert_eq!(linux_kind(&dir, name, Unknown)?, kind);
                    actual.push((name.to_owned(), kind));
                    Ok(())
                })
                .unwrap();
            actual.sort_by(|a, b| a.0.cmp(&b.0));
            assert_eq!(reference, actual);
            assert_eq!(reader.scratch.capacity(), 16 * 1024);
        }
        symlink("visible.py", path.join("alias.py")).unwrap();
        assert!(linux_kind(&dir, "alias.py", Unknown).is_err());
        assert!(portable(&dir, |_, _| Ok(())).is_err());
        assert!(reader.read(&dir, |_, _| Ok(())).is_err());
    }
}
